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
RED_THE_THIRD_TIME = """
from pathlib import Path

def test_add():
    for run in ("first", "second"):
        try:
            return Path("SHARED", run).mkdir()
        except FileExistsError:
            pass
    assert False, "the third time"
"""
GREEN_AFTER_ANOTHER = """
ready = []

def test_0_first():
    ready.append(1)

def test_add():
    assert ready
"""
ONE_AT_A_TIME = """
import os, time
from pathlib import Path

def test_add():
    mine = Path("SHARED", str(os.getpid()))
    mine.mkdir()
    try:
        until = time.monotonic() + 4
        while len(others := list(mine.parent.iterdir())) == 1 and time.monotonic() < until:
            time.sleep(0.05)
        assert len(others) == 1
        time.sleep(0.2)
    finally:
        mine.rmdir()
"""
IMPORTS_LATE = """
import pytest

@pytest.fixture
def add():
    from src.sums import add
    return add

def test_add(add):
    assert add(2, 3) == 5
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


@pytest.mark.parametrize("key", ["file", "test"])
@pytest.mark.parametrize("outside", ["{repo}/", "../{name}/"], ids=["absolute", "dots"])
def test_a_path_out_of_the_copy_is_refused_and_the_repo_stays_as_it_was(
    repo: Path, capsys: pytest.CaptureFixture[str], key: str, outside: str
) -> None:
    one = bug("test_add")
    one[key] = outside.format(repo=repo, name=repo.name) + one[key]
    assert planted_bugs.main(repo, [one]) == 1
    assert "not a path in the repo" in capsys.readouterr().out
    assert (repo / "src/sums.py").read_text(encoding="utf-8") == CODE


@pytest.mark.parametrize(
    ("tests", "new", "says"),
    [
        (GREEN_AFTER_ANOTHER, "b + a", "red without a bug"),
        (ONE_AT_A_TIME, "b + a", "red without a bug"),
        (RED_THE_THIRD_TIME, "b + a", "red without a bug"),
        (IMPORTS_LATE, "a +", "THE TEST DID NOT RUN"),
    ],
    ids=["after another test", "next to others", "the third time", "a fixture that breaks"],
)
def test_red_for_another_reason_is_not_seen(
    repo: Path,
    tmp_path_factory: pytest.TempPathFactory,
    capsys: pytest.CaptureFixture[str],
    tests: str,
    new: str,
    says: str,
) -> None:
    shared = tmp_path_factory.mktemp("shared")  # every run has a copy of its own
    _ = (repo / "tests/test_sums.py").write_text(tests.replace("SHARED", str(shared)), "utf-8")
    bugs = [bug("test_add", new=new)]
    if tests == GREEN_AFTER_ANOTHER:
        bugs.append(bug("test_0_first", new=new))
    assert planted_bugs.main(repo, bugs) == 1
    assert says in capsys.readouterr().out
