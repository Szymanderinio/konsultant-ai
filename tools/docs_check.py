"""Docs that agents and people rely on must stay true. Fails `make ci` when:

- a relative link in a tracked Markdown file points at a path that does not exist;
- CLAUDE.md grows past its line budget (it loads into every agent session);
- a decision record in docs/decisions/ misses a required section or the index.
Stdlib only.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

CLAUDE_MD_MAX_LINES = 100
ADR_FILE = re.compile(r"^\d{4}-[a-z0-9-]+\.md$")
ADR_SECTIONS = ("## Status", "## Context", "## Decision", "## Consequences")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)


def tracked_markdown(repo: Path) -> list[Path]:
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "*.md"], capture_output=True, text=True, check=True
    ).stdout
    return [repo / line for line in out.splitlines() if line]


def broken_links(repo: Path, files: list[Path]) -> list[str]:
    found: list[str] = []
    for md in files:
        text = FENCE.sub("", md.read_text(encoding="utf-8"))
        for match in LINK.finditer(text):
            target = match.group(1)
            if re.match(r"^[a-z]+:", target) or target.startswith("#"):
                continue
            path = target.split("#", 1)[0]
            if not (md.parent / path).exists():
                found.append(f"{md.relative_to(repo)}: broken link to {target}")
    return found


def claude_md_budget(repo: Path) -> list[str]:
    path = repo / "CLAUDE.md"
    if not path.exists():
        return ["CLAUDE.md is missing"]
    lines = len(path.read_text(encoding="utf-8").splitlines())
    if lines > CLAUDE_MD_MAX_LINES:
        return [f"CLAUDE.md has {lines} lines; budget {CLAUDE_MD_MAX_LINES}: move detail to docs/"]
    return []


def decision_records(repo: Path) -> list[str]:
    folder = repo / "docs" / "decisions"
    index_path = folder / "README.md"
    index = index_path.read_text(encoding="utf-8") if index_path.exists() else ""
    found: list[str] = []
    for adr in sorted(folder.glob("*.md")):
        if not ADR_FILE.match(adr.name) or adr.name.startswith("0000-"):
            continue
        text = adr.read_text(encoding="utf-8")
        found += [f"{adr.name}: missing `{s}`" for s in ADR_SECTIONS if s not in text]
        if f"({adr.name})" not in index:
            found.append(f"{adr.name}: not listed in docs/decisions/README.md")
    return found


def main(repo: Path | None = None) -> int:
    repo = repo or Path.cwd()
    found = broken_links(repo, tracked_markdown(repo))
    found += claude_md_budget(repo) + decision_records(repo)
    for problem in found:
        print(f"docs: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
