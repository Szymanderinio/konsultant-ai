"""Plants bugs one at a time in a copy of the repo and says which ones their tests do not see.

    uv run python tools/planted_bugs.py bugs.json

The file is a list of {"file", "old", "new", "test"}: a text that the file has once, the same text
with the bug, and the test that has to see it (`tests/unit/test_agent.py::test_name`).

Two things made "caught" false before, so the tool does not leave them to memory. Every test runs
three times without a bug first, alone and next to others, as it will with the bug: a test that is
red there stops the run. And each bug has its own test: another one that goes red says nothing about
it. Read the line with the reason: a test can also be red for something that is not the bug.

Exit 1: a bug was not seen, or the run says nothing. Stdlib only.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import cast

CLEAN_RUNS = 3
AT_ONCE = 4


def copy_of(repo: Path, to: Path) -> Path:
    """What git would commit: no secrets and no models, which are ignored."""
    command = ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    names = subprocess.run(command, cwd=repo, check=True, capture_output=True, text=True).stdout
    for name in filter(None, names.split("\0")):
        if (repo / name).is_file():
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.copy(repo / name, to / name)
    return to


def leaves(name: str) -> bool:
    """Out of the copy, where a bug would stay in the repo itself."""
    path = Path(name.split("::")[0])
    return path.is_absolute() or ".." in path.parts


def run(copy: Path, test: str) -> tuple[str, str]:
    """ "passed", "failed" or "did not run", and the first line that says why. A fixture that breaks
    has the exit code of a test that failed, so the summary of pytest decides."""
    options = ["-q", "-rfE", "-p", "no:cacheprovider", "-o", "pythonpath=src ."]
    command = [sys.executable, "-m", "pytest", *options, test]
    done = subprocess.run(command, cwd=copy, check=False, capture_output=True, text=True)
    lines = done.stdout.splitlines()
    why = [line.removeprefix("E  ").strip() for line in lines if line.startswith(("E  ", "ERROR"))]
    failed = any(line.startswith("FAILED") for line in lines)
    how = "passed" if done.returncode == 0 else "failed" if failed else "did not run"
    return how, why[0] if why else ""


def try_clean(repo: Path, test: str) -> tuple[str, str]:
    with tempfile.TemporaryDirectory() as folder:
        return run(copy_of(repo, Path(folder)), test)


def try_bug(repo: Path, bug: dict[str, str]) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as folder:
        copy = copy_of(repo, Path(folder))
        text = (copy / bug["file"]).read_text(encoding="utf-8")
        if text.count(bug["old"]) != 1:
            return False, f"NOT PLANTED: {text.count(bug['old'])} places in {bug['file']}"
        _ = (copy / bug["file"]).write_text(text.replace(bug["old"], bug["new"]), encoding="utf-8")
        how, why = run(copy, bug["test"])
    if how == "failed":
        return True, f"seen: {why}"
    return False, "NOT SEEN" if how == "passed" else f"THE TEST DID NOT RUN: {why}"


def main(repo: Path, bugs: list[dict[str, str]]) -> int:
    for name in [bug[key] for bug in bugs for key in ("file", "test")]:
        if leaves(name):
            print(f"not a path in the repo: {name}")
            return 1
    tests = sorted({bug["test"] for bug in bugs}) * CLEAN_RUNS
    with ThreadPoolExecutor(AT_ONCE) as pool:
        clean = list(pool.map(try_clean, [repo] * len(tests), tests))
        for test, (how, why) in zip(tests, clean, strict=True):
            if how != "passed":
                print(f"red without a bug, so the rest would mean nothing: {test}: {why}")
                return 1
        results = list(pool.map(try_bug, [repo] * len(bugs), bugs))
    for bug, (_, says) in zip(bugs, results, strict=True):
        print(f"{bug['test'].split('::')[-1]} | {bug['old']} -> {bug['new']} | {says}"[:300])
    seen = sum(ok for ok, _ in results)
    print(f"{seen} of {len(bugs)} planted bugs seen")
    return 0 if bugs and seen == len(bugs) else 1


if __name__ == "__main__":
    given = cast(list[dict[str, str]], json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    sys.exit(main(Path.cwd(), given))
