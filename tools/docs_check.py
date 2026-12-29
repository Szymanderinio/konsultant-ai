"""Docs that agents and people rely on must stay true. Fails `make ci` when:

- a relative link in a Markdown file points at a path git does not know (a file that exists only
  because it is ignored, like `.env`, would be missing in CI's fresh checkout);
- CLAUDE.md grows past its line budget (it loads into every agent session);
- a decision record in docs/decisions/ is misnamed, misses a required section or the index, or has a
  table of evidence that nobody can repeat;
- a test count in the README table differs from what pytest collects in that folder;
- a milestone is `done` in docs/status.md without a link to its audit, or the Status block at the
  top of the README does not name the last one done;
- the results at the top of the README differ from the table `make compare-search` wrote.
Stdlib only.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

CLAUDE_MD_MAX_LINES = 100
ADR_FILE = re.compile(r"^\d{4}-[a-z0-9-]+\.md$")
ADR_SECTIONS = ("## Status", "## Context", "## Decision", "## Alternatives", "## Consequences")
TABLE = re.compile(r"(?:^\|.*\n?)+", re.MULTILINE)
COMMAND = re.compile(r"`make [a-z-]+|`experiments/\w+\.py")
LINK = re.compile(r"\[[^\]]*\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)


def repo_files(repo: Path) -> set[str]:
    """Tracked files plus new ones not ignored: what a fresh checkout will have after the commit."""
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--cached", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return {line for line in out.splitlines() if line and (repo / line).exists()}


def tracked_markdown(repo: Path) -> list[Path]:
    return [repo / f for f in sorted(repo_files(repo)) if f.endswith(".md")]


def broken_links(repo: Path, files: list[Path]) -> list[str]:
    known = repo_files(repo)
    folders = {str(parent) for f in known for parent in Path(f).parents}
    found: list[str] = []
    for md in files:
        text = FENCE.sub("", md.read_text(encoding="utf-8"))
        base = md.parent.relative_to(repo)
        for match in LINK.finditer(text):
            target = match.group(1)
            if re.match(r"^[a-z]+:", target) or target.startswith("#"):
                continue
            path = target.split("#", 1)[0]
            joined = path.lstrip("/") if path.startswith("/") else str(base / path)
            resolved = os.path.normpath(joined)
            if resolved not in known and resolved not in folders:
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
        if adr.name == "README.md" or adr.name.startswith("0000-"):
            continue
        if not ADR_FILE.match(adr.name):
            found.append(f"{adr.name}: decision records are named NNNN-kebab-title.md")
            continue
        text = adr.read_text(encoding="utf-8")
        found += [
            f"{adr.name}: missing `{s}`"
            for s in ADR_SECTIONS
            if not re.search(rf"^{re.escape(s)}\s*$", text, re.MULTILINE)
        ]
        if f"({adr.name})" not in index:
            found.append(f"{adr.name}: not listed in docs/decisions/README.md")
        found += [
            f"{adr.name}: table {n} of the evidence names no `make` target or `experiments/` script"
            for n in tables_without_a_command(text)
        ]
    return found


def tables_without_a_command(text: str) -> list[int]:
    """Counted from 1. The command is in the text before the table or in the paragraph after it."""
    evidence = re.search(r"^## Evidence\s*$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    around = TABLE.split(evidence.group(1)) if evidence else [""]
    return [
        n
        for n, (before, after) in enumerate(pairwise(around), start=1)
        if not COMMAND.search(before) and not COMMAND.search(after.strip().split("\n\n")[0])
    ]


# README table rows `| <net> | ... | <count> |` and the test folder each one counts.
TEST_NETS = {
    "Unit": "tests/unit",
    "Guardrails": "tests/repo_tools",
    "Integration": "tests/integration",
    "Corpus": "tests/corpus",
}
COLLECTED = re.compile(r"(\d+) tests? collected")


def collected(repo: Path, folder: str) -> int:
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
         "-m", "integration or not integration", folder],
        cwd=repo, capture_output=True, text=True, check=False,
    )  # fmt: skip
    match = COLLECTED.search(run.stdout)
    return int(match.group(1)) if match else 0


def test_counts(repo: Path) -> list[str]:
    readme = repo / "README.md"
    if not readme.exists():
        return []
    found: list[str] = []
    for line in readme.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0] in TEST_NETS and cells[-1].isdigit():
            net, listed = cells[0], cells[-1]
            actual = collected(repo, TEST_NETS[net])
            if actual != int(listed):
                found.append(f"README.md: {net} tests listed as {listed}, collected {actual}")
    return found


MILESTONE_DONE = re.compile(r"^\| (M\d+) [^|]*\| done \|(.*)$", re.MULTILINE)
README_STATUS = re.compile(r"^> \*\*Status:\*\*.*(?:\n>.*)*", re.MULTILINE)


def milestones(repo: Path) -> list[str]:
    status, readme = repo / "docs" / "status.md", repo / "README.md"
    if not (status.exists() and readme.exists()):
        return []
    done = list(MILESTONE_DONE.finditer(status.read_text(encoding="utf-8")))
    found = [
        f"docs/status.md: {row.group(1)} is done without a link to its audit"
        for row in done
        if "](audits/" not in row.group(2)
    ]
    if done:
        last = done[-1].group(1)
        block = README_STATUS.search(readme.read_text(encoding="utf-8"))
        if block is None or not re.search(rf"\b{last}\b", block.group(0)):
            said = f"does not name {last}, the last milestone done in docs/status.md"
            found.append(f"README.md: the Status block {said}")
    return found


COMPARED = re.compile(
    r"<!-- make compare-search: start -->(.*)<!-- make compare-search: end -->", re.S
)
SHORT_ROW = re.compile(r"^\| ([^|]+) \| ([^|]+) \| (\d+ of \d+) \|$", re.MULTILINE)
SHORT_TIMES = re.compile(
    r"finish\s+within\s+([\d.]+)\s+s,\s+and\s+without\s+it\s+within\s+([\d.]+)\s+s"
)


def short_results(repo: Path) -> list[str]:
    """The results at the top of the README are copied by hand from the generated table below."""
    readme = repo / "README.md"
    text = readme.read_text(encoding="utf-8") if readme.exists() else ""
    table = COMPARED.search(text)
    lines = table.group(1).splitlines() if table else []
    said: list[str] = []
    for short in SHORT_ROW.finditer(text):
        search, reranker, hits = (short[n] for n in range(1, 4))
        start = f"| {search} | {reranker} |"
        if not any(line.startswith(start) and f"({hits})" in line for line in lines):
            said.append(f"{hits} for {search} with {reranker}")
    for times in SHORT_TIMES.finditer(text):
        ends = [f"| {seconds} |" for seconds in (times[1], times[2])]
        if not all(any(line.endswith(end) for line in lines) for end in ends):
            said.append(f"{times[1]} s and {times[2]} s")
    return [f"README.md: the top says {what}; make compare-search does not" for what in said]


def main(repo: Path | None = None) -> int:
    repo = repo or Path.cwd()
    found = broken_links(repo, tracked_markdown(repo))
    found += claude_md_budget(repo) + decision_records(repo) + test_counts(repo) + milestones(repo)
    found += short_results(repo)
    for problem in found:
        print(f"docs: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
