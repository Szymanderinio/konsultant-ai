"""The tool that plants bugs must not say "seen" when nobody saw one."""

import subprocess
from pathlib import Path

import pytest

from tools import planted_bugs

CODE = "def add(a, b):\n    return a + b\n"
TESTS = """
from src.sums import add

def test_add():
    assert add(2, 3) == 5

def test_weak():
    assert add(0, 0) == 0
"""
RED_NOW_AND_THEN = """
from pathlib import Path

def test_add():
    runs = Path("runs")
    n = len(runs.read_text()) if runs.exists() else 0
    runs.write_text("x" * (n + 1))
    assert n < 2
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for name, text in {"src/sums.py": CODE, "tests/test_sums.py": TESTS}.items():
        (tmp_path / name).parent.mkdir()
        _ = (tmp_path / name).write_text(text, encoding="utf-8")
    _ = (tmp_path / "pyproject.toml").write_text("[tool.pytest]\n", encoding="utf-8")
    _ = subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def bug(test: str, old: str = "a + b", new: str = "a - b") -> dict[str, str]:
    return {"file": "src/sums.py", "old": old, "new": new, "test": f"tests/test_sums.py::{test}"}


def test_a_bug_that_its_test_sees_passes_with_the_reason(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert planted_bugs.main(repo, [bug("test_add")]) == 0
    assert "seen: assert -1 == 5" in capsys.readouterr().out
    assert (repo / "src/sums.py").read_text(encoding="utf-8") == CODE


@pytest.mark.parametrize(
    ("bugs", "says"),
    [
        # The other test would go red, and that says nothing about this one.
        ([bug("test_add"), bug("test_weak")], "NOT SEEN\n1 of 2 planted bugs seen"),
        ([bug("test_add", old="a * b")], "NOT PLANTED: 0 places"),
        ([bug("test_add", new="a +")], "THE TEST DID NOT RUN"),
        ([bug("test_gone")], "red without a bug"),
    ],
)
def test_what_was_not_seen_fails_the_run(
    repo: Path, capsys: pytest.CaptureFixture[str], bugs: list[dict[str, str]], says: str
) -> None:
    assert planted_bugs.main(repo, bugs) == 1
    assert says in capsys.readouterr().out


def test_a_test_that_is_red_now_and_then_stops_the_run(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _ = (repo / "tests/test_sums.py").write_text(RED_NOW_AND_THEN, encoding="utf-8")
    assert planted_bugs.main(repo, [bug("test_add")]) == 1
    assert "red without a bug" in capsys.readouterr().out
