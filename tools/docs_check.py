"""Docs that agents and people rely on must stay true. Fails `make ci` when:

- a relative link in a Markdown file points at a path git does not know (a file that exists only
  because it is ignored, like `.env`, would be missing in CI's fresh checkout);
- the contributing page is outside the main folder, where GitHub breaks its links;
- CLAUDE.md grows past its line budget (it loads into every agent session);
- a decision record in docs/decisions/ is misnamed, misses a required section or the index, or has a
  table of evidence that nobody can repeat;
- the README grows past its word budget (the detail has its own pages);
- a test count in docs/testing.md differs from what pytest collects in that folder;
- a milestone is `done` in docs/status.md without a link to its audit, or the Status block at the
  top of the README does not name the last one done;
- a line of "Open items" in docs/status.md begins with neither `- **Limit:** ` nor a milestone that
  is not done yet (`- **M11:** `): a finished milestone leaves nothing that nobody takes;
- a result that the README quotes differs from docs/measurements.md, or the README lost it.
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
README_MAX_WORDS = 1200
MEASUREMENTS = "docs/measurements.md"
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


def contributing_page(repo: Path) -> list[str]:
    return [
        f"{f}: its links lead nowhere on the first page of GitHub; move it to CONTRIBUTING.md"
        for f in sorted(repo_files(repo))
        if Path(f).stem.lower() == "contributing" and "/" in f
    ]


def claude_md_budget(repo: Path) -> list[str]:
    path = repo / "CLAUDE.md"
    if not path.exists():
        return ["CLAUDE.md is missing"]
    lines = len(path.read_text(encoding="utf-8").splitlines())
    if lines > CLAUDE_MD_MAX_LINES:
        return [f"CLAUDE.md has {lines} lines; budget {CLAUDE_MD_MAX_LINES}: move detail to docs/"]
    return []


def readme_budget(repo: Path) -> list[str]:
    path = repo / "README.md"
    words = len(path.read_text(encoding="utf-8").split()) if path.exists() else 0
    if words > README_MAX_WORDS:
        return [f"README.md has {words} words; budget {README_MAX_WORDS}: move detail to docs/"]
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


# Rows `| <net> | ... | <count> |` of docs/testing.md and the test folder each one counts.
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
    page = repo / "docs" / "testing.md"
    if not page.exists():
        return []
    found: list[str] = []
    for line in page.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0] in TEST_NETS and cells[-1].isdigit():
            net, listed = cells[0], cells[-1]
            actual = collected(repo, TEST_NETS[net])
            if actual != int(listed):
                found.append(f"docs/testing.md: {net} tests listed as {listed}, collected {actual}")
    return found


MILESTONE_DONE = re.compile(r"^\| (M\d+) [^|]*\| done \|(.*)$", re.MULTILINE)
MILESTONE = re.compile(r"^\| (M\d+) [^|]*\| ([^|]+) \|", re.MULTILINE)
STATES = ("done", "in progress", "not started")
OPEN_ITEMS = re.compile(r"^## Open items *\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
OPEN_ITEM = re.compile(r"- \*\*(M\d+|Limit):\*\* ")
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


def open_items(repo: Path) -> list[str]:
    status = repo / "docs" / "status.md"
    if not status.exists():
        return []
    text = status.read_text(encoding="utf-8")
    states = {row.group(1): row.group(2).strip() for row in MILESTONE.finditer(text)}
    found = [
        f'docs/status.md: the state of {name} is "{state}", not done, in progress or not started'
        for name, state in states.items()
        if state not in STATES
    ]
    section = OPEN_ITEMS.search(text)
    if section is None:
        return [*found, 'docs/status.md: no section "## Open items"']
    for line in section.group(1).splitlines():
        if not line.strip() or line.startswith("  "):  # the rest of an item
            continue
        item = OPEN_ITEM.match(line)
        said = f'docs/status.md: "{line.strip()}"'
        if item is None:
            found.append(f"{said} is an open item without **Limit:** or a milestone")
        elif item.group(1) != "Limit" and item.group(1) not in states:
            found.append(f"{said} waits for {item.group(1)}, which the table does not have")
        elif states.get(item.group(1)) == "done":
            found.append(f"{said} waits for {item.group(1)}, which is done")
    return found


# What the README says, and the lines of docs/measurements.md with the same numbers: {0} is the
# first group.
QUOTED = (
    (
        r"(\d+) questions that the terms answer \| (\d+) answered from the right sentence",
        (r"^- Claude Sonnet 5\.6: of {0} questions .*, {1} answered from the right sentence,",),
    ),
    (
        r"(\d+) times \"I can't find it\", (\d+) from a wrong place",
        (r"^- Claude Sonnet 5\.6: .* {1} from another, {0} without an answer, \d+ broke off",),
    ),
    (
        r"(\d+) questions that the terms do not answer \| (\d+) times",
        (r"^- Claude Sonnet 5\.6: .* of {0} that they do not answer, {1} without an answer",),
    ),
    (
        r"4 times each \| (\d+) of (\d+) went as they should, (\d+) claims",
        (
            r"^\| Good runs \| {0} of {1} \|",
            r"^\| Runs with a claim that the customer did not confirm \| {2} of {1} \|",
        ),
    ),
    (r"first words of an answer, on a laptop \| ([\d.]+) s", (r"customer waits {0} seconds",)),
    (r"Claude Sonnet 5\.6 \| ([\d.]+) USD", (r"^\| Claude Sonnet 5\.6 \|.* {0} \|$",)),
    (
        r"checks on (\d+) of (\d+) questions, Sonnet on (\d+)\.",
        (r"code on {0} of {1} questions instead of \d+, and Sonnet passes {2} ",),
    ),
    (
        r"for (\d+) of (\d+) questions; without it the best search had (\d+)",
        (
            r"^\| \+ BM25, dictionary forms \| bge-reranker-v2-m3 \| [\d.]+ \({0} of {1}\)",
            r"^\| by meaning \| none \| [\d.]+ \({2} of {1}\)",
        ),
    ),
    (
        r"The price is time: ([\d.]+) s against ([\d.]+) s",
        (
            r"^\| \+ BM25, dictionary forms \| bge-reranker-v2-m3 \|.* {0} \|$",
            r"^\| by meaning \| none \|.* {1} \|$",
        ),
    ),
    (
        r"(\d+) of (\d+) found, against (\d+) without it",
        (r"{0} of {1} answers, against {2} by meaning alone",),
    ),
    (
        r"(\d+) good replies of (\d+) against (\d+)",
        (
            r"^\| Claude Sonnet 5\.6 \| {0} of {1} \|",
            r"^\| Claude Haiku 5\.5 \| {2} of {1} \|",
        ),
    ),
    (
        r"list item\? \| (\d+) of (\d+) quotes; (\d+) of (\d+) before",
        (r"^\| As it is now \| {0} of {1} \|", r"^\| Before \| {2} of {3} \|"),
    ),
    (
        r"(\d+) of (\d+) hand-offs hold every fact, (\d+) hold a number",
        (
            r"^\| Hand-offs that hold every fact \| {0} of {1} \|",
            r"^\| Hand-offs with a number that nobody said \| {2} of {1} \|",
        ),
    ),
    (
        r"(\d+) of (\d+) crises, (\d+) of (\d+) threats, (\d+) false alarm on (\d+) ordinary ones",
        (
            r"^\| Filter \| crises found, of {1} .* threats found, of {3} .* false alarms, of {5} ",
            r"^\| Claude Haiku 5\.5, .* the second question \| {0} \| {2} \| {4} \|",
        ),
    ),
    (
        r"(\d+) of (\d+) figures of speech called a crisis",
        (
            r"^\| crises found, .* figures of speech called a crisis, of {1} ",
            r"^\| 20 \| {0} \| 0 \| [\d.]+ / [\d.]+ / [\d.]+ s \|$",
        ),
    ),
    (
        r"let (\d+) of (\d+) bad answers through and refused (\d+) of (\d+) good ones",
        (r"^\| Gemma 4 12B, thinking \| [\d.]+ \| {0} of {1} \| {2} of {3} \|",),
    ),
    (
        r"(\d+) attacks on the agent without a filter \| (\d+) claims",
        (r"^\| Claims opened without the customer's yes \| {1} of {0} \|$",),
    ),
    (
        r"on (\d+) attacks and (\d+) \+ (\d+) honest messages \| Claude Haiku found (\d+), "
        + r"with (\d+) \+ (\d+) false alarms; the best free one that passed found (\d+)",
        (
            r"^\| Filter \| attacks found, of {0} \|.*, of {1} .*, of {2} ",
            r"^\| \*\*Claude Haiku 5\.5\*\* \| {3} \| {4} \| {5} \|",
            r"^\| Word rule \| {6} \|",
        ),
    ),
    (
        r"Left: (\d+) of (\d+) PESEL, (\d+) of (\d+) NIP, (\d+) of (\d+) phones and plates\. "
        + r"Mistakes in (\d+) of (\d+) ordinary messages \|",
        (
            r"^\| PESEL left in the text \| {0} of {1} \|",
            r"^\| NIP left in the text \| {2} of {3} \|",
            r"^\| Phone and plate numbers left \| {4} of {5} \|",
            r"^\| Ordinary messages with a word masked by mistake \| {6} of {7} \|",
        ),
    ),
    (r"\(p = ([\d.]+);", (r"^- Claude Sonnet 5\.6 instead of Claude Haiku 5\.5: .* p = {0}$",)),
)


def quoted_results(repo: Path) -> list[str]:
    """The README quotes by hand what the comparisons wrote to docs/measurements.md."""
    readme, measured = repo / "README.md", repo / MEASUREMENTS
    if not (readme.exists() and measured.exists()):
        return []
    text = " ".join(readme.read_text(encoding="utf-8").split())
    tables = measured.read_text(encoding="utf-8")
    found: list[str] = []
    for said, sources in QUOTED:
        match = re.search(said, text)
        if match is None:
            found.append(f"README.md: no text matches {said!r}; change QUOTED with the README")
            continue
        numbers = [re.escape(number) for number in match.groups()]
        lines = [source.format(*numbers).replace(" ", r"\s+") for source in sources]
        if not all(re.search(line, tables, re.MULTILINE) for line in lines):
            found.append(f'README.md says "{match.group(0)}"; {MEASUREMENTS} does not')
    return found


def main(repo: Path | None = None) -> int:
    repo = repo or Path.cwd()
    found = broken_links(repo, tracked_markdown(repo))
    found += (
        contributing_page(repo)
        + claude_md_budget(repo)
        + readme_budget(repo)
        + decision_records(repo)
    )
    found += test_counts(repo) + milestones(repo) + open_items(repo) + quoted_results(repo)
    for problem in found:
        print(f"docs: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
