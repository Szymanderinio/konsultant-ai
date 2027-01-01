"""The pre-commit hook: no secrets, big files, raw data, Python that ruff refuses, wrong types or
red unit tests.

Checks the staged state (what the commit will contain), types and tests on the files on disk:
- refused paths: `.env` / `.env.*` (but `.env.example`), anything under `data/raw/`;
- files over 1 MB (documents and vectors live outside git: docs/spec.md, M1);
- added lines that look like a key: Anthropic, Langfuse, Hugging Face, AWS, private keys;
- Python files that `ruff check` or `ruff format --check` refuses;
- the types of the whole repository, when the commit touches Python or the settings (8 s);
- the unit tests, when the commit touches what they read, and the tests of the tools and hooks, when
  it touches those. The rest of `make ci` stays a command to run before the commit.
Paths are read NUL-separated and unquoted (spaces, Polish letters), and the diff is read as text, so
a key in a file git calls binary is still found.
Stdlib only: `python3 -I tools/git_hooks/pre_commit.py`.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 1_000_000
RUFF = Path(".venv/bin/ruff")  # git runs a hook in the root of the repository
PYTEST = Path(".venv/bin/pytest")
BASEDPYRIGHT = Path(".venv/bin/basedpyright")
TESTS = {  # the tests, and the paths that they read
    "tests/unit": (
        "src/", "tests/", "eval/", "experiments/", "tools/", "data/", "pyproject.toml", "uv.lock",
        "docs/measurements.md",
    ),
    "tests/repo_tools": ("tools/", "tests/repo_tools/", ".claude/", ".githooks/", "pyproject.toml"),
    "tests/repo_tools/test_repo_checks.py": (
        "README.md", "docs/measurements.md", "docs/testing.md",
    ),
}  # fmt: skip
SECRET_PATH = re.compile(r"(^|/)\.env(\.(?!example$)[^/]+)?$|^data/raw/")
SECRET_TEXT = {
    "Anthropic key": re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}"),
    "Langfuse key": re.compile(r"\b[sp]k-lf-[0-9a-f-]{20,}"),
    "Hugging Face token": re.compile(r"\bhf_[A-Za-z0-9]{30,}"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}


def git(*args: str) -> str:
    """The output as text; bytes that are not (the diff of a picture) become a question mark."""
    return subprocess.run(
        ["git", *args], capture_output=True, encoding="utf-8", errors="replace", check=True
    ).stdout


def path_problems(paths: list[str], sizes: dict[str, int]) -> list[str]:
    found: list[str] = []
    for path in paths:
        if SECRET_PATH.search(path):
            found.append(f"{path}: secrets and raw data are never committed (.gitignore)")
        elif sizes.get(path, 0) > MAX_BYTES:
            found.append(f"{path}: {sizes[path]} bytes; files over 1 MB stay out of git")
    return found


def text_problems(diff: str) -> list[str]:
    found: list[str] = []
    current = ""
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("+") and not line.startswith("+++"):
            found.extend(
                f"{current}: {kind} found in an added line; keep it in .env"
                for kind, pattern in SECRET_TEXT.items()
                if pattern.search(line)
            )
    return found


def staged_sizes(paths: list[str]) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for path in paths:
        size = git("cat-file", "-s", f":{path}").strip()
        sizes[path] = int(size) if size.isdigit() else 0
    return sizes


def staged_paths(kinds: str = "ACMR") -> list[str]:
    out = git("diff", "--cached", "--name-only", "--no-renames", "-z", f"--diff-filter={kinds}")
    return [path for path in out.split("\0") if path]


def staged_diff() -> str:
    options = ["--cached", "--text", "--unified=0", "--diff-filter=ACMR"]
    return git("-c", "core.quotePath=false", "diff", *options)


def lint_problems(paths: list[str]) -> list[str]:
    """Without `make install` there is no ruff: CI is the check then."""
    if not RUFF.exists():
        return []
    found: list[str] = []
    # ruff matches `per-file-target-version` only against an absolute path.
    for path in (p for p in paths if p.endswith(".py") and not Path(p).is_symlink()):
        code = git("show", f":{path}")
        for command in (["check", "--quiet", "--output-format=concise"], ["format", "--check"]):
            result = subprocess.run(
                [str(RUFF), *command, "--stdin-filename", str(Path(path).absolute()), "-"],
                input=code, capture_output=True, text=True, check=False,
            )  # fmt: skip
            if result.returncode != 0:
                said = (result.stdout + result.stderr).strip()
                found.append(f"{path}: ruff {command[0]} refuses it. {said}")
    return found


def type_problems(paths: list[str]) -> list[str]:
    """A warning stops the commit too, as in `make lint`."""
    touched = any(path.endswith(".py") or path in {"pyproject.toml", "uv.lock"} for path in paths)
    if not touched or not BASEDPYRIGHT.exists():
        return []
    result = subprocess.run([str(BASEDPYRIGHT)], capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return []
    said = "\n".join((result.stdout + result.stderr).strip().splitlines()[-15:])
    return [f"the types are wrong. {said}"]


def test_problems(paths: list[str]) -> list[str]:
    tests = [
        name
        for name, read in TESTS.items()
        if Path(name).exists() and any(path.startswith(read) for path in paths)
    ]
    if not PYTEST.exists():
        print(f"pre-commit: no {PYTEST} here, so the tests were not run", file=sys.stderr)
        return []
    if not tests:
        return []
    # git tells a hook where its index is; a test with a repository of its own would write to ours.
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    result = subprocess.run(
        [str(PYTEST), "-q", "--no-header", *tests],
        capture_output=True, text=True, check=False, env=env,
    )  # fmt: skip
    if result.returncode == 0:
        return []
    said = "\n".join((result.stdout + result.stderr).strip().splitlines()[-15:])
    return [f"the tests are red. {said}"]


def main() -> int:
    paths = staged_paths()
    found = path_problems(paths, staged_sizes(paths)) + text_problems(staged_diff())
    found += lint_problems(paths)
    touched = staged_paths("ACMRTD")
    found = found or type_problems(touched) or test_problems(touched)
    for problem in found:
        print(f"pre-commit: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
