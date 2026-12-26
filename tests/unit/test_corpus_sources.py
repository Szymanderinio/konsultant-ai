"""`data/sources.toml` is the corpus contract: every document pinned by URL and SHA-256."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources

VALID = """
[[document]]
id = "a"
scope = "ac"
publisher = "P"
title = "T"
url = "https://example.com/a.pdf"
sha256 = "{sha}"
pages = 3
"""


def test_the_committed_sources_cover_oc_ac_and_assistance() -> None:
    sources = load_sources(SOURCES)

    assert 5 <= len(sources) <= 8
    assert {s.scope for s in sources} == {"oc", "ac", "assistance"}


def test_duplicate_ids_are_refused(tmp_path: Path) -> None:
    path = tmp_path / "sources.toml"
    path.write_text(VALID.format(sha="0" * 64) * 2)

    with pytest.raises(ValueError, match="duplicate document ids: a"):
        load_sources(path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("sha256", "ABC"),
        ("sha256", "0" * 63),
        ("sha256", "A" * 64),
        ("url", "http://example.com/a.pdf"),
        ("pages", "0"),
        ("id", "../a"),
    ],
)
def test_a_source_without_a_checkable_pin_is_refused(
    tmp_path: Path, field: str, value: str
) -> None:
    text = VALID.format(sha="0" * 64)
    old = next(line for line in text.splitlines() if line.startswith(f"{field} ="))
    new = f"{field} = {value}" if field == "pages" else f'{field} = "{value}"'
    path = tmp_path / "sources.toml"
    path.write_text(text.replace(old, new))

    with pytest.raises(ValidationError):
        load_sources(path)


def test_an_unknown_field_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "sources.toml"
    path.write_text(VALID.format(sha="0" * 64) + 'shasum = "typo"\n')

    with pytest.raises(ValidationError, match="shasum"):
        load_sources(path)
