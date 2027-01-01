"""Plants bugs one at a time in a copy of the repo and says which ones their tests do not see.

    uv run python tools/planted_bugs.py bugs.json

The file is a list of {"file", "old", "new", "test"}: a text that the file has once, the same text
with the bug, and the test that has to see it (`tests/unit/test_agent.py::test_name`).

Two things made "caught" false before, so the tool does not leave them to memory. Every test runs
three times on the copy without a bug first, and a test that is red there stops the run. And each
bug has its own test: another one that goes red says nothing about it. Read the line with the
reason: a test can also be red for something that is not the bug.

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
FAILED = 1  # what pytest exits with when a test failed; 2 to 5 say that it did not run


def copy_of(repo: Path, to: Path) -> Path:
    """What git would commit: no secrets and no models, which are ignored."""
    command = ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    names = subprocess.run(command, cwd=repo, check=True, capture_output=True, text=True).stdout
    for name in filter(None, names.split("\0")):
        if (repo / name).is_file():
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.copy(repo / name, to / name)
    return to


def run(copy: Path, *tests: str) -> tuple[int, str]:
    """The exit code of pytest and the first line that says why."""
    options = ["-q", "-p", "no:cacheprovider", "-o", "pythonpath=src ."]
    command = [sys.executable, "-m", "pytest", *options, *tests]
    done = subprocess.run(command, cwd=copy, check=False, capture_output=True, text=True)
    lines = [line for line in done.stdout.splitlines() if line.startswith(("E  ", "ERROR"))]
    return done.returncode, lines[0].removeprefix("E  ").strip() if lines else ""


def try_bug(repo: Path, bug: dict[str, str]) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory() as folder:
        copy = copy_of(repo, Path(folder))
        text = (copy / bug["file"]).read_text(encoding="utf-8")
        if text.count(bug["old"]) != 1:
            return False, f"NOT PLANTED: {text.count(bug['old'])} places in {bug['file']}"
        _ = (copy / bug["file"]).write_text(text.replace(bug["old"], bug["new"]), encoding="utf-8")
        code, why = run(copy, bug["test"])
    if code == FAILED:
        return True, f"seen: {why}"
    return False, "NOT SEEN" if code == 0 else f"THE TEST DID NOT RUN: {why}"


def main(repo: Path, bugs: list[dict[str, str]]) -> int:
    tests = sorted({bug["test"] for bug in bugs})
    with tempfile.TemporaryDirectory() as folder:
        copy = copy_of(repo, Path(folder))
        for _ in range(CLEAN_RUNS):
            code, why = run(copy, *tests)
            if code:
                print(f"red without a bug, so nothing below would mean a thing: {why}")
                return 1
    with ThreadPoolExecutor(AT_ONCE) as pool:
        results = list(pool.map(try_bug, [repo] * len(bugs), bugs))
    for bug, (_, says) in zip(bugs, results, strict=True):
        print(f"{bug['test'].split('::')[-1]} | {bug['old']} -> {bug['new']} | {says}"[:300])
    seen = sum(ok for ok, _ in results)
    print(f"{seen} of {len(bugs)} planted bugs seen")
    return 0 if bugs and seen == len(bugs) else 1


if __name__ == "__main__":
    given = cast(list[dict[str, str]], json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    sys.exit(main(Path.cwd(), given))
