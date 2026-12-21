"""Fail when the periodic quality audit is overdue.

An audit is a dated report in `docs/audits/` (`YYYY-MM-DD.md` or `YYYY-MM-DD-2.md`, written by the
`audit` skill).
This counts the commits since the last commit that added a new report (editing an old one does not
count); more than MAX_COMMITS fails `make ci`, so the audit cannot slide. Stdlib only.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

MAX_COMMITS = 20
# Only a dated name counts (`YYYY-MM-DD.md`, a second one that day `YYYY-MM-DD-2.md`):
# `docs/audits/2-skip.md` must not reset the clock.
REPORTS = ":(glob)docs/audits/[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*.md"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def commits_since_audit(repo: Path) -> int:
    last = git(repo, "log", "-1", "--diff-filter=A", "--format=%H", "--", REPORTS)
    if not last:
        return int(git(repo, "rev-list", "--count", "HEAD"))
    return int(git(repo, "rev-list", "--count", f"{last}..HEAD"))


def report_staged(repo: Path) -> bool:
    """A new report waiting in the index: the commit that adds it must pass `make ci` too."""
    return bool(git(repo, "diff", "--cached", "--name-only", "--diff-filter=A", "--", REPORTS))


def main(repo: Path | None = None) -> int:
    repo = repo or Path.cwd()
    count = commits_since_audit(repo)
    if count > MAX_COMMITS and report_staged(repo):
        print(f"audit: {count} commits since the last report; the new report is staged")
        return 0
    if count > MAX_COMMITS:
        reason = f"audit due: {count} commits since the last report in docs/audits/"
        print(f"{reason} (limit {MAX_COMMITS}); run the `audit` skill.", file=sys.stderr)
        return 1
    print(f"audit: {count}/{MAX_COMMITS} commits since the last report")
    return 0


if __name__ == "__main__":
    sys.exit(main())
