"""The git hooks, checked on their rules and once end to end in a throwaway repository."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools.git_hooks.commit_msg import problems
from tools.git_hooks.pre_commit import path_problems, text_problems

ROOT = Path(__file__).resolve().parents[2]

# Built by concatenation so this file itself never contains a key-shaped literal.
FAKE_ANTHROPIC = "sk-" + "ant-" + "a" * 40
FAKE_HF = "hf" + "_" + "A" * 34


@pytest.mark.parametrize(
    "message",
    [
        "feat(health): readiness with per-probe deadlines",
        "fix: cancel probes when the client disconnects",
        "feat(api)!: drop the v0 health route\n\nBREAKING CHANGE: use /health/ready",
        "Merge branch 'feat/rag'",
        'Revert "feat: add config"\n\nThis reverts commit abc.',
        "fixup! feat(health): readiness",
        "feat: " + "x" * 66,  # 72 characters, the most a subject may have
        'Reapply "feat: add config"',
        "docs: decisions log\n\n# Zmiany do złożenia (a comment by a git that speaks Polish)",
    ],
)
def test_commit_message_accepted(message: str) -> None:
    assert problems(message) == []


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("added health check", "subject must be"),
        ("Feat: readiness", "subject must be"),
        ("feat(health): " + "x" * 70, "at most 72"),
        ("feat: dodaje sprawdzanie zdrowia usług", "in English"),
        ("feat: x\n\nCo-Authored-By: Claude <noreply@anthropic.com>", "AI attribution"),
        ("feat: x\n\nGenerated with [Claude Code](https://claude.com)", "AI attribution"),
        ("feat: x\n\nClaude-Session: abc", "AI attribution"),
    ],
)
def test_commit_message_refused(message: str, expected: str) -> None:
    assert any(expected in p for p in problems(message))


def test_merge_subject_skips_only_the_subject_rules() -> None:
    found = problems("Merge whatever\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nzażółć")
    assert any("AI attribution" in p for p in found)
    assert any("in English" in p for p in found)
    assert not any("subject" in p for p in found)


def test_diff_below_the_scissors_line_is_not_the_message() -> None:
    scissors = "# " + "-" * 24 + " >8 " + "-" * 24
    message = f"feat: add service\n{scissors}\n+MSG = 'usługa'\n"
    assert problems(message) == []


def test_human_co_author_is_allowed() -> None:
    assert problems("feat: x\n\nCo-Authored-By: Jan Kowalski <jan@example.com>") == []


@pytest.mark.parametrize("path", [".env", "config/.env.local", ".env.prod", "data/raw/owu-1.pdf"])
def test_secret_and_raw_paths_refused(path: str) -> None:
    assert path_problems([path], {}) != []


def test_env_example_and_small_files_pass_but_big_files_do_not() -> None:
    sizes = {".env.example": 300, "eval/golden.jsonl": 40_000, "data/vectors.npy": 5_000_000}
    found = path_problems(list(sizes), sizes)
    assert found == ["data/vectors.npy: 5000000 bytes; files over 1 MB stay out of git"]


def test_added_key_is_found_and_named_by_file() -> None:
    diff = f"+++ b/src/x.py\n+API_KEY = '{FAKE_ANTHROPIC}'\n+++ b/n.md\n+token {FAKE_HF}\n"
    assert text_problems(diff) == [
        "src/x.py: Anthropic key found in an added line; keep it in .env",
        "n.md: Hugging Face token found in an added line; keep it in .env",
    ]


@pytest.mark.parametrize(
    ("kind", "secret"),
    [
        ("Langfuse key", "sk-" + "lf-" + "0a1b2c3d-" * 4),
        ("Langfuse key", "pk-" + "lf-" + "0a1b2c3d-" * 4),
        ("AWS access key", "AKI" + "A" + "B2C3" * 4),
        ("private key", "-----BEGIN " + "RSA PRIVATE" + " KEY-----"),
    ],
)
def test_every_other_kind_of_key_is_found(kind: str, secret: str) -> None:
    found = text_problems(f"+++ b/x.py\n+KEY = '{secret}'\n")
    assert found == [f"x.py: {kind} found in an added line; keep it in .env"]


def test_removed_lines_and_placeholders_pass() -> None:
    diff = f"+++ b/.env.example\n-OLD={FAKE_ANTHROPIC}\n+ANTHROPIC_API_KEY=\n"
    assert text_problems(diff) == []


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "T")
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    for name, script in [("pre-commit", "pre_commit.py"), ("commit-msg", "commit_msg.py")]:
        hook = hooks / name
        target = ROOT / "tools" / "git_hooks" / script
        hook.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{target}" "$@"\n')
        hook.chmod(0o755)
    git(tmp_path, "config", "core.hooksPath", str(hooks))
    return tmp_path


def test_hooks_block_a_real_commit_with_a_key_and_a_bad_message(repo: Path) -> None:
    (repo / "config.py").write_text(f"KEY = '{FAKE_ANTHROPIC}'\n")
    git(repo, "add", "config.py")
    blocked = git(repo, "commit", "-m", "feat: add config")
    assert blocked.returncode != 0
    assert "Anthropic key" in blocked.stderr

    (repo / "config.py").write_text("KEY = None\n")
    git(repo, "add", "config.py")
    bad_message = git(repo, "commit", "-m", "wip")
    assert bad_message.returncode != 0
    assert "subject must be" in bad_message.stderr

    ok = git(repo, "commit", "-m", "feat: add config")
    assert ok.returncode == 0, ok.stderr


def test_file_names_with_spaces_and_polish_letters_commit(repo: Path) -> None:
    docs = repo / "docs"
    docs.mkdir()
    for name in ["owu warta.md", "ogólne.md"]:
        (docs / name).write_text("# OWU\n")
        git(repo, "add", f"docs/{name}")
    ok = git(repo, "commit", "-m", "docs: add terms")
    assert ok.returncode == 0, ok.stderr


def test_key_in_a_file_git_calls_binary_is_still_found(repo: Path) -> None:
    (repo / "blob.bin").write_bytes(b"\x00\x01ANTHROPIC_API_KEY=" + FAKE_ANTHROPIC.encode())
    git(repo, "add", "blob.bin")
    blocked = git(repo, "commit", "-m", "feat: add blob")
    assert blocked.returncode != 0
    assert "Anthropic key" in blocked.stderr


def test_verbose_commit_with_polish_text_in_the_diff_passes(repo: Path) -> None:
    (repo / "msg.py").write_text("MSG = 'usługa'\n")
    git(repo, "add", "msg.py")
    editor = repo / "editor.py"
    editor.write_text(
        "import pathlib, sys\np = pathlib.Path(sys.argv[1])\n"
        + "p.write_text('feat: add message\\n' + p.read_text())\n"
    )
    env = {**os.environ, "GIT_EDITOR": f'"{sys.executable}" "{editor}"'}
    run = subprocess.run(
        ["git", "-C", str(repo), "commit", "-v"], capture_output=True, text=True, env=env
    )
    assert run.returncode == 0, run.stderr


@pytest.mark.parametrize(
    ("code", "said"),
    [("import os\n", "F401"), ("x = {  1:2 }\n", "ruff format"), ("x = 1\n", None)],
)
@pytest.mark.parametrize("new_file", [True, False])
def test_python_that_ruff_refuses_is_not_committed(
    repo: Path, code: str, said: str | None, new_file: bool
) -> None:
    # The staged text counts: the file on disk is already right in every case.
    (repo / ".venv/bin").mkdir(parents=True)
    (repo / ".venv/bin/ruff").symlink_to(ROOT / ".venv/bin/ruff")
    if not new_file:
        (repo / "żółw.py").write_text("z = 0\n", encoding="utf-8")
        git(repo, "add", "żółw.py")
        assert git(repo, "commit", "-m", "feat: w").returncode == 0
    (repo / "żółw.py").write_text(code, encoding="utf-8")
    git(repo, "add", "żółw.py")
    (repo / "żółw.py").write_text("y = 1\n", encoding="utf-8")

    result = git(repo, "commit", "-m", "feat: x")

    assert (result.returncode == 0) == (said is None), result.stderr
    assert said is None or (said in result.stderr and "żółw.py" in result.stderr)


def test_a_file_with_its_own_python_version_is_checked_against_that_version(repo: Path) -> None:
    # Python 3.14 drops these parentheses, and the hooks have to run on 3.9.
    (repo / ".venv/bin").mkdir(parents=True)
    (repo / ".venv/bin/ruff").symlink_to(ROOT / ".venv/bin/ruff")
    (repo / "pyproject.toml").write_text(
        '[tool.ruff]\ntarget-version = "py314"\nper-file-target-version = { "old/**" = "py39" }\n'
    )
    (repo / "old").mkdir()
    (repo / "old/a.py").write_text("try:\n    pass\nexcept (KeyError, ValueError):\n    pass\n")
    git(repo, "add", "old/a.py")

    ok = git(repo, "commit", "-m", "feat: old")

    assert ok.returncode == 0, ok.stderr


def test_a_picture_and_a_link_to_a_file_that_is_no_python_are_committed(repo: Path) -> None:
    (repo / ".venv/bin").mkdir(parents=True)
    (repo / ".venv/bin/ruff").symlink_to(ROOT / ".venv/bin/ruff")
    (repo / "demo.png").write_bytes(b"\x89PNG\r\n\x1a\n\xff\xfe")
    (repo / "link.py").symlink_to("a file with spaces")
    git(repo, "add", "demo.png", "link.py")

    ok = git(repo, "commit", "-m", "docs: add a picture")

    assert ok.returncode == 0, ok.stderr


@pytest.mark.parametrize(
    ("staged", "committed"), [("a.py", False), ("pyproject.toml", False), ("docs/a.md", True)]
)
def test_a_type_warning_anywhere_stops_a_commit_of_code(
    repo: Path, staged: str, committed: bool
) -> None:
    (repo / ".venv/bin").mkdir(parents=True)
    (repo / ".venv/bin/basedpyright").symlink_to(ROOT / ".venv/bin/basedpyright")
    # `make lint` refuses a warning too, and that one is easy to miss.
    (repo / "other.py").write_text("def f(a):\n    return a\n")
    (repo / staged).parent.mkdir(exist_ok=True)
    (repo / staged).write_text("")
    git(repo, "add", staged)

    result = git(repo, "commit", "-m", "feat: x")

    assert (result.returncode == 0) == committed, result.stderr
    assert committed or ("the types are wrong" in result.stderr and "other.py" in result.stderr)


@pytest.mark.parametrize(
    ("staged", "check", "committed"),
    [
        ("eval/labels.jsonl", "assert False", False),
        ("src/a.py", "assert False", False),
        ("data/sources.toml", "assert False", False),
        ("tests/integration/test_b.py", "assert False", False),
        ("experiments/a.py", "assert False", False),
        ("tools/a.sh", "assert False", False),
        ("pyproject.toml", "assert False", False),
        ("docs/measurements.md", "assert False", False),
        ("docs/a.md", "assert False", True),
        ("eval/labels.jsonl", "assert not [n for n in os.environ if n.startswith('GIT_I')]", True),
    ],
)
def test_a_commit_that_the_unit_tests_read_needs_them_green(
    repo: Path, staged: str, check: str, committed: bool
) -> None:
    (repo / ".venv/bin").mkdir(parents=True)
    (repo / ".venv/bin/pytest").symlink_to(ROOT / ".venv/bin/pytest")
    (repo / "tests/unit").mkdir(parents=True)
    (repo / "tests/unit/test_a.py").write_text(f"import os\n\n\ndef test_a():\n    {check}\n")
    (repo / staged).parent.mkdir(parents=True, exist_ok=True)
    (repo / staged).write_text("")
    git(repo, "add", staged)

    result = git(repo, "commit", "-m", "feat: x")

    assert (result.returncode == 0) == committed, result.stderr
    assert committed or "the tests are red" in result.stderr


def with_tests(repo: Path, folder: str, check: str) -> None:
    (repo / ".venv/bin").mkdir(parents=True)
    (repo / ".venv/bin/pytest").symlink_to(ROOT / ".venv/bin/pytest")
    for name, body in {"tests/unit": "pass", folder: check}.items():
        (repo / name).mkdir(parents=True, exist_ok=True)
        test = f"test_{Path(name).name}"
        (repo / name / f"{test}.py").write_text(f"def {test}():\n    {body}\n")


def test_code_beside_a_document_needs_green_unit_tests(repo: Path) -> None:
    with_tests(repo, "tests/unit", "assert False")
    (repo / "a.md").write_text("")
    (repo / "src").mkdir()
    (repo / "src/a.py").write_text("")
    git(repo, "add", "a.md", "src/a.py")
    assert git(repo, "commit", "-m", "feat: x").returncode != 0


@pytest.mark.parametrize(
    ("staged", "committed"),
    [
        ("tools/a.sh", False),
        (".claude/settings.json", False),
        (".githooks/a", False),
        ("tests/repo_tools/data.txt", False),
        ("pyproject.toml", False),
        ("src/a.py", True),
    ],
)
def test_a_change_of_the_tools_needs_their_own_tests_green(
    repo: Path, staged: str, committed: bool
) -> None:
    with_tests(repo, "tests/repo_tools", "assert False")
    (repo / staged).parent.mkdir(parents=True, exist_ok=True)
    (repo / staged).write_text("")
    git(repo, "add", staged)
    result = git(repo, "commit", "-m", "feat: x")
    assert (result.returncode == 0) == committed, result.stderr


@pytest.mark.parametrize(
    ("staged", "committed"),
    [("README.md", False), ("docs/testing.md", False), ("docs/a.md", True)],
)
def test_a_number_in_a_document_needs_the_test_that_reads_it(
    repo: Path, staged: str, committed: bool
) -> None:
    with_tests(repo, "tests/repo_tools", "pass")
    checks = repo / "tests/repo_tools/test_repo_checks.py"
    checks.write_text("def test_numbers():\n    assert False\n")
    (repo / staged).parent.mkdir(parents=True, exist_ok=True)
    (repo / staged).write_text("")
    git(repo, "add", staged)
    result = git(repo, "commit", "-m", "docs: x")
    assert (result.returncode == 0) == committed, result.stderr


def test_a_file_that_becomes_a_link_needs_green_unit_tests(repo: Path) -> None:
    (repo / "src").mkdir()
    (repo / "src/a.py").write_text("")
    git(repo, "add", "src/a.py")
    assert git(repo, "commit", "-m", "feat: a").returncode == 0
    with_tests(repo, "tests/unit", "assert False")
    (repo / "src/a.py").unlink()
    (repo / "src/a.py").symlink_to("b.py")
    git(repo, "add", "src/a.py")
    assert git(repo, "commit", "-m", "feat: x").returncode != 0


def test_a_worktree_without_the_tools_says_that_nothing_was_tested(repo: Path) -> None:
    (repo / "src").mkdir()
    (repo / "src/a.py").write_text("")
    git(repo, "add", "src/a.py")
    result = git(repo, "commit", "-m", "feat: x")
    assert result.returncode == 0
    assert "the tests were not run" in result.stderr


def test_a_commit_that_only_deletes_needs_green_unit_tests_too(repo: Path) -> None:
    (repo / "src").mkdir()
    (repo / "src/a.py").write_text("")
    git(repo, "add", "src/a.py")
    assert git(repo, "commit", "-m", "feat: a").returncode == 0
    (repo / ".venv/bin").mkdir(parents=True)
    (repo / ".venv/bin/pytest").symlink_to(ROOT / ".venv/bin/pytest")
    (repo / "tests/unit").mkdir(parents=True)
    (repo / "tests/unit/test_a.py").write_text("def test_a():\n    assert False\n")
    git(repo, "rm", "-q", "src/a.py")

    refused = git(repo, "commit", "-m", "feat: drop a")

    assert refused.returncode != 0
    assert "the tests are red" in refused.stderr


def test_env_file_is_refused_end_to_end(repo: Path) -> None:
    (repo / ".env").write_text("X=1\n")
    git(repo, "add", "-f", ".env")
    blocked = git(repo, "commit", "-m", "feat: add env")
    assert blocked.returncode != 0
    assert ".env: secrets" in blocked.stderr


def test_file_over_1_mb_is_refused_end_to_end(repo: Path) -> None:
    (repo / "big.bin").write_bytes(b"0" * 1_500_000)
    git(repo, "add", "big.bin")
    blocked = git(repo, "commit", "-m", "feat: add big")
    assert blocked.returncode != 0
    assert "1 MB" in blocked.stderr


def test_revert_after_a_conflict_passes_the_message_hook(repo: Path) -> None:
    """`git revert --no-edit` skips commit-msg; `revert --continue` after a conflict runs it."""
    for value in ("A = 1\n", "A = 2\n"):
        (repo / "a.py").write_text(value)
        git(repo, "add", "a.py")
        assert git(repo, "commit", "-m", f"feat: set {value.strip()}").returncode == 0
    assert git(repo, "revert", "--no-edit", "HEAD~1").returncode != 0, "expected a conflict"
    (repo / "a.py").write_text("A = 0\n")
    git(repo, "add", "a.py")

    run = subprocess.run(
        ["git", "-C", str(repo), "revert", "--continue"],
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_EDITOR": "true"},
    )

    assert run.returncode == 0, run.stderr
