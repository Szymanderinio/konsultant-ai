"""The audit clock and the docs checks, each on a throwaway repository."""

import re
import subprocess
from pathlib import Path

import pytest

from tools import audit_due, docs_check


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.email", "t@example.com")
    git(tmp_path, "config", "user.name", "T")
    git(tmp_path, "config", "core.hooksPath", "/dev/null")
    return tmp_path


def commit(repo: Path, path: str, text: str = "x") -> None:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", f"chore: {path}")


def test_audit_counts_commits_since_the_last_report(repo: Path) -> None:
    commit(repo, "a.py")
    commit(repo, "docs/audits/2026-12-21.md")
    for i in range(3):
        commit(repo, f"f{i}.py")

    assert audit_due.commits_since_audit(repo) == 3


def test_editing_an_old_report_does_not_reset_the_clock(repo: Path) -> None:
    commit(repo, "docs/audits/2026-12-21.md", "first")
    commit(repo, "a.py")
    commit(repo, "docs/audits/2026-12-21.md", "typo fixed")

    assert audit_due.commits_since_audit(repo) == 2


def test_audit_readme_is_not_a_report(repo: Path) -> None:
    commit(repo, "docs/audits/README.md")
    commit(repo, "a.py")

    assert audit_due.commits_since_audit(repo) == 2


def test_a_file_without_a_date_name_is_not_a_report(repo: Path) -> None:
    commit(repo, "docs/audits/2026-12-21.md")
    commit(repo, "a.py")
    commit(repo, "docs/audits/2-skip.md")

    assert audit_due.commits_since_audit(repo) == 2


def test_a_second_report_on_the_same_day_resets_the_clock(repo: Path) -> None:
    commit(repo, "docs/audits/2026-12-21.md")
    commit(repo, "a.py")
    commit(repo, "docs/audits/2026-12-21-2.md")

    assert audit_due.commits_since_audit(repo) == 0


def test_audit_fails_only_past_the_limit(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(audit_due, "MAX_COMMITS", 2)
    commit(repo, "docs/audits/2026-12-21.md")
    commit(repo, "a.py")
    commit(repo, "b.py")
    assert audit_due.main(repo) == 0

    commit(repo, "c.py")
    assert audit_due.main(repo) == 1
    assert "audit due: 3 commits" in capsys.readouterr().err


def test_a_staged_new_report_lets_its_own_commit_pass(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(audit_due, "MAX_COMMITS", 1)
    commit(repo, "a.py")
    commit(repo, "b.py")
    assert audit_due.main(repo) == 1

    (repo / "docs" / "audits").mkdir(parents=True)
    (repo / "docs" / "audits" / "2026-12-22.md").write_text("# Audit\n")
    git(repo, "add", "docs/audits/2026-12-22.md")
    assert audit_due.main(repo) == 0


def test_docs_check_main_fails_on_any_problem_and_names_it(
    repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repo / "CLAUDE.md").write_text("line\n" * docs_check.CLAUDE_MD_MAX_LINES)
    assert docs_check.main(repo) == 0

    (repo / "CLAUDE.md").write_text("line\n" * (docs_check.CLAUDE_MD_MAX_LINES + 1))
    assert docs_check.main(repo) == 1
    assert "docs: CLAUDE.md has 101 lines" in capsys.readouterr().err


def test_every_folder_of_tests_has_its_count_in_the_docs() -> None:
    # A row under another name would not be compared with pytest, and nothing would say so.
    root = Path(__file__).resolve().parents[2]
    page = (root / "docs" / "testing.md").read_text(encoding="utf-8")
    folders = {
        f"tests/{path.name}" for path in (root / "tests").iterdir() if any(path.glob("*.py"))
    }
    assert set(docs_check.TEST_NETS.values()) == folders
    for net in docs_check.TEST_NETS:
        assert re.search(rf"^\| {net} \|.*\| \d+ \|$", page, re.MULTILINE), net


def test_broken_relative_link_is_reported_but_urls_anchors_and_code_are_not(repo: Path) -> None:
    commit(repo, "docs/spec.md", "# Spec\n")
    commit(
        repo,
        "README.md",
        (
            "[spec](docs/spec.md#m1) [web](https://example.com) [top](#run-it)\n"
            + "[gone](docs/missing.md)\n```\n[in code](not/checked.md)\n```\n"
        ),
    )

    found = docs_check.broken_links(repo, docs_check.tracked_markdown(repo))

    assert found == ["README.md: broken link to docs/missing.md"]


@pytest.mark.parametrize("path", ["docs/contributing.md", ".github/CONTRIBUTING.md"])
def test_the_contributing_page_is_in_the_main_folder(repo: Path, path: str) -> None:
    commit(repo, "CONTRIBUTING.md", "# Contributing\n")
    commit(repo, "docs/spec.md", "# Spec\n")
    assert docs_check.contributing_page(repo) == []

    commit(repo, path, "# Contributing\n\n[spec](spec.md)\n")
    assert docs_check.contributing_page(repo) == [
        f"{path}: its links lead nowhere on the first page of GitHub; move it to CONTRIBUTING.md"
    ]


def test_links_resolve_against_what_git_will_commit(repo: Path) -> None:
    (repo / ".gitignore").write_text(".env\n")
    (repo / ".env").write_text("SECRET=1\n")
    commit(repo, "docs/spec.md", "# Spec\n")
    commit(repo, "src/app.py")
    (repo / "docs" / "new.md").write_text("# New, not yet committed\n")
    commit(
        repo,
        "README.md",
        (
            '[env](.env) [titled](docs/missing.md "Title") [root](/docs/spec.md)\n'
            + "[folder](src/) [new](docs/new.md) [up](docs/../docs/spec.md)\n"
        ),
    )

    found = docs_check.broken_links(repo, docs_check.tracked_markdown(repo))

    assert found == [
        "README.md: broken link to .env",
        "README.md: broken link to docs/missing.md",
    ]


def test_claude_md_budget(repo: Path) -> None:
    (repo / "CLAUDE.md").write_text("line\n" * docs_check.CLAUDE_MD_MAX_LINES)
    assert docs_check.claude_md_budget(repo) == []

    (repo / "CLAUDE.md").write_text("line\n" * (docs_check.CLAUDE_MD_MAX_LINES + 1))
    assert "budget" in docs_check.claude_md_budget(repo)[0]


def test_decision_record_needs_its_sections_and_an_index_entry(repo: Path) -> None:
    folder = repo / "docs" / "decisions"
    folder.mkdir(parents=True)
    complete = "\n".join(docs_check.ADR_SECTIONS)
    (folder / "0000-template.md").write_text("template, not checked")
    (folder / "0001-python.md").write_text(complete)
    (folder / "0002-health.md").write_text("## Status\n## Context\n### Decision\n")
    (folder / "0003_Cache.md").write_text("no sections")
    (folder / "README.md").write_text("- [0001](0001-python.md)\n")

    found = docs_check.decision_records(repo)

    assert found == [
        "0002-health.md: missing `## Decision`",
        "0002-health.md: missing `## Alternatives`",
        "0002-health.md: missing `## Consequences`",
        "0002-health.md: not listed in docs/decisions/README.md",
        "0003_Cache.md: decision records are named NNNN-kebab-title.md",
    ]


def test_a_table_of_evidence_names_the_command_that_made_it(repo: Path) -> None:
    folder = repo / "docs" / "decisions"
    folder.mkdir(parents=True)
    table = "| Way | good |\n|---|---|\n| a | 5 |\n"
    rest = "## Status\n## Context\n## Decision\n## Alternatives\n## Consequences\n"
    (folder / "README.md").write_text("[1](0001-agent.md)\n")
    record = folder / "0001-agent.md"

    by_hand = f"`make compare`:\n\n{table}\nBy hand.\n\n{table}"
    record.write_text(f"{rest}{table}## Evidence\n\n{by_hand}")
    assert docs_check.decision_records(repo) == [
        "0001-agent.md: table 2 of the evidence names no `make` target or `experiments/` script"
    ]

    record.write_text(f"{rest}## Evidence\n\n{table}\n`experiments/ways.py`, 2026.\n\nMore.\n")
    assert docs_check.decision_records(repo) == []


def test_the_listed_test_counts_must_match_the_collected_tests(repo: Path) -> None:
    tests = repo / "tests" / "unit"
    tests.mkdir(parents=True)
    (tests / "test_x.py").write_text("def test_a():\n    pass\n\ndef test_b():\n    pass\n")
    page = repo / "docs" / "testing.md"
    page.parent.mkdir()
    page.write_text("| Net | What | Tests |\n|---|---|---|\n| Unit | rules | 3 |\n")

    assert docs_check.test_counts(repo) == ["docs/testing.md: Unit tests listed as 3, collected 2"]

    page.write_text("| Net | What | Tests |\n|---|---|---|\n| Unit | rules | 2 |\n")
    assert docs_check.test_counts(repo) == []


STATUS = """# Status

| Milestone | State | Evidence |
|---|---|---|
| M0 Foundation | done | green; audit in [`audits/2026-12-21.md`](audits/2026-12-21.md) |
| M1 Corpus | done | {m1} |
| M2 Chunking | not started | |
"""
AUDITED = "green; audit in [`audits/2026-12-26.md`](audits/2026-12-26.md)"


def test_the_readme_status_names_the_last_done_milestone(repo: Path) -> None:
    commit(repo, "docs/status.md", STATUS.format(m1=AUDITED))
    commit(repo, "README.md", "# T\n\n> **Status:** M0 is built.\n> M2 is next.\n\nM1 is below.\n")
    assert docs_check.milestones(repo) == [
        "README.md: the Status block does not name M1, the last milestone done in docs/status.md"
    ]

    commit(repo, "README.md", "# T\n\n> **Status:** M0 and\n> M1 are done.\n")
    assert docs_check.milestones(repo) == []


def test_a_done_milestone_links_its_audit(repo: Path) -> None:
    commit(repo, "docs/status.md", STATUS.format(m1="green, commit `abc1234`"))
    commit(repo, "README.md", "> **Status:** M0 and M1 are done.\n")

    assert docs_check.milestones(repo) == ["docs/status.md: M1 is done without a link to its audit"]


OPEN = STATUS.format(m1=AUDITED) + "\n## Open items\n\n"


def test_an_open_item_waits_for_a_milestone_that_is_not_done(repo: Path) -> None:
    fine = (
        "- **M2:** the second page.\n- **Limit:** no question names a paragraph,\n  hardly ever.\n"
    )
    commit(repo, "docs/status.md", f"{OPEN}{fine}\n## Later\n\n- Not an open item.\n")
    assert docs_check.open_items(repo) == []

    commit(repo, "docs/status.md", f"{OPEN}{fine}- **M1:** a script.\n- **M7:** a page.\n")
    assert docs_check.open_items(repo) == [
        'docs/status.md: "- **M1:** a script." waits for M1, which is done',
        'docs/status.md: "- **M7:** a page." waits for M7, which the table does not have',
    ]


@pytest.mark.parametrize(
    "line",
    [
        "- Later.",
        "* Later.",
        "+ Later.",
        "1. Later.",
        " - Later.",
        "-\tLater.",
        "Later.",
        "### Later",
    ],
)
def test_an_open_item_without_a_label_is_refused_however_it_is_written(
    repo: Path, line: str
) -> None:
    commit(repo, "docs/status.md", f"{OPEN}- **M2:** the second page.\n{line}\n")
    assert docs_check.open_items(repo) == [
        f'docs/status.md: "{line.strip()}" is an open item without **Limit:** or a milestone'
    ]


@pytest.mark.parametrize("heading", ["## Open Items", "## Open items:", "## Known gaps", ""])
def test_open_items_under_another_heading_are_not_lost(repo: Path, heading: str) -> None:
    commit(repo, "docs/status.md", STATUS.format(m1=AUDITED) + f"\n{heading}\n\n- Later.\n")
    assert docs_check.open_items(repo) == ['docs/status.md: no section "## Open items"']


@pytest.mark.parametrize("state", ["Done", "**done**", "done (2026-12-31)", "closed"])
def test_a_milestone_has_one_of_three_states(repo: Path, state: str) -> None:
    row = f"| M5 Agent | {state} | |\n"
    commit(repo, "docs/status.md", f"{row}\n## Open items\n")
    assert docs_check.open_items(repo) == [
        f'docs/status.md: the state of M5 is "{state}", not done, in progress or not started'
    ]


def test_a_repository_without_a_status_page_has_no_open_items(repo: Path) -> None:
    assert docs_check.open_items(repo) == []


def test_a_repository_with_nothing_done_needs_no_status_line(repo: Path) -> None:
    commit(repo, "docs/status.md", "| M0 Foundation | not started | |\n")
    commit(repo, "README.md", "# T\n")

    assert docs_check.milestones(repo) == []


def test_a_readme_over_its_budget_is_reported(repo: Path) -> None:
    commit(repo, "README.md", "word " * 1200)
    assert docs_check.readme_budget(repo) == []

    commit(repo, "README.md", "word " * 1201)
    assert docs_check.readme_budget(repo) == [
        "README.md has 1201 words; budget 1200: move detail to docs/"
    ]


ROOT = Path(__file__).resolve().parents[2]
README = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())


def quoted_after(repo: Path, readme: str) -> list[str]:
    """What the check says about this README beside the real measurements."""
    commit(repo, "README.md", readme)
    measured = (ROOT / docs_check.MEASUREMENTS).read_text(encoding="utf-8")
    (repo / "docs").mkdir(exist_ok=True)
    (repo / docs_check.MEASUREMENTS).write_text(measured, encoding="utf-8")
    return docs_check.quoted_results(repo)


def test_the_real_readme_quotes_what_was_measured() -> None:
    assert docs_check.quoted_results(ROOT) == []


@pytest.mark.parametrize("said", [said for said, _ in docs_check.QUOTED])
def test_every_quoted_number_is_compared_with_its_table(repo: Path, said: str) -> None:
    match = re.search(said, README)
    assert match is not None
    for group in range(1, match.re.groups + 1):
        changed = f"{README[: match.start(group)]}777{README[match.end(group) :]}"
        found = quoted_after(repo, changed)
        assert len(found) == 1, (group, found)
        assert "777" in found[0]
        assert found[0].endswith("docs/measurements.md does not")


def test_a_result_that_left_the_readme_is_reported(repo: Path) -> None:
    # Otherwise a new wording would switch the comparison off, and nothing would say so.
    found = quoted_after(repo, README.replace("went as they should", "were fine"))

    assert len(found) == 1
    assert found[0].startswith("README.md: no text matches")


def test_a_repository_without_measurements_is_not_compared(repo: Path) -> None:
    commit(repo, "README.md", "# T\n")

    assert docs_check.quoted_results(repo) == []
