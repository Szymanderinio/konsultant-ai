"""`tools/github_links.py`: the links as GitHub shows them, on pages kept here."""

import json
from collections.abc import Callable

import pytest

from tools import github_links

HOME = "/owner/repo"
README = """<nav><a href="/owner/repo/blob/main/not-in-the-text.md">x</a></nav>
<article class="markdown-body entry-content"><h1>Repo</h1>
<a href="/owner/repo/blob/main/docs/spec.md#m1">spec</a> <a href="#run-it">run</a>
<a href="https://example.com/x">outside</a> <a href="/other/repo/blob/main/a.md">other</a>
<img src="/owner/repo/raw/main/docs/a.svg"></article>"""
# The second tab comes inside JSON, with its quotes and brackets escaped.
TEXT = '<article class="markdown-body"><a href="/owner/repo/blob/main/spec.md">s</a></article>'
TAB = json.dumps({"richText": TEXT}).translate({ord("<"): "\\u003c", ord(">"): "\\u003e"})

type Fetch = Callable[[str], tuple[int, str]]


def site(**changed: tuple[int, str]) -> Fetch:
    pages = {
        HOME: (200, README),
        f"{HOME}?tab=contributing-ov-file": (200, TAB),
        f"{HOME}/blob/main/docs/spec.md": (200, ""),
        f"{HOME}/raw/main/docs/a.svg": (200, ""),
        f"{HOME}/blob/main/spec.md": (200, ""),
    }
    pages |= {f"{HOME}{path}": answer for path, answer in changed.items()}
    return lambda path: pages.get(path, (404, ""))


def test_only_links_of_the_text_to_this_repository_are_read() -> None:
    assert github_links.links("owner/repo", README) == [
        "/owner/repo/blob/main/docs/spec.md",
        "/owner/repo/raw/main/docs/a.svg",
    ]
    assert github_links.links("owner/repo", TAB) == ["/owner/repo/blob/main/spec.md"]


def test_every_link_that_works_is_silent() -> None:
    assert github_links.problems("owner/repo", site()) == []


def test_a_link_that_leads_nowhere_on_github_is_named_with_its_page() -> None:
    fetch = site(**{"/blob/main/spec.md": (404, "")})
    assert github_links.problems("owner/repo", fetch) == [
        "contributing: 404 /owner/repo/blob/main/spec.md"
    ]


@pytest.mark.parametrize("answer", [(200, "<html>another layout</html>"), (429, README)])
def test_a_page_that_cannot_be_read_is_not_a_page_without_mistakes(answer: tuple[int, str]) -> None:
    assert github_links.problems("owner/repo", site(**{"": answer})) == [
        f"README: no links read, HTTP {answer[0]}"
    ]


@pytest.mark.parametrize(
    "remote",
    [
        "https://github.com/owner/repo.git",
        "https://github.com/owner/repo",
        "git@github.com:owner/repo.git",
    ],
)
def test_the_name_of_the_repository_comes_from_the_remote(remote: str) -> None:
    assert github_links.name(remote) == "owner/repo"


def test_the_command_fails_when_a_link_leads_nowhere(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(github_links, "origin", lambda: "owner/repo")
    monkeypatch.setattr(github_links, "fetch", site())
    assert github_links.main() == 0
    monkeypatch.setattr(github_links, "fetch", site(**{"/raw/main/docs/a.svg": (404, "")}))
    assert github_links.main() == 1
    assert "README: 404 /owner/repo/raw/main/docs/a.svg" in capsys.readouterr().err
