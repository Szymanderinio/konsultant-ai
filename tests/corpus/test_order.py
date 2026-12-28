"""The real documents are read in the order of their chapters."""

import re
from itertools import pairwise

import pytest

from konsultant_ai.corpus.blocks import load_blocks
from konsultant_ai.corpus.build import CONVERTED, SOURCES
from konsultant_ai.corpus.sources import load_sources

pytestmark = pytest.mark.corpus

SOURCE = {source.id: source for source in load_sources(SOURCES)}
CHAPTER = {document: r"§\s*(\d+)" for document in SOURCE} | {
    "oc-ustawa": r"Art\.\s*(\d+)",
    "generali-assistance": r"Rozdział\s+(\d+)",
}


@pytest.mark.parametrize("document", SOURCE)
def test_chapter_numbers_only_rise(document: str) -> None:
    blocks = load_blocks(CONVERTED, SOURCE[document])
    found = [re.match(CHAPTER[document], block.text) for block in blocks]
    numbers = [int(match[1]) for match in found if match]

    assert len(numbers) > 5
    assert [(a, b) for a, b in pairwise(numbers) if b < a] == []


@pytest.mark.parametrize("document", SOURCE)
def test_every_line_with_only_a_chapter_number_is_a_heading(document: str) -> None:
    # The title of the chapter goes in front of its chunks: a missed number gives them the title of
    # the chapter before.
    blocks = load_blocks(CONVERTED, SOURCE[document])
    alone = [b for b in blocks if re.fullmatch(r"\W*(§|Rozdział)\s*\d+\W*", b.text)]

    assert [block.text for block in alone if not block.is_heading] == []


def test_every_chapter_number_of_generali_is_followed_by_its_title() -> None:
    # Rising numbers are not enough: "Rozdział 3" was in order and in the middle of its chapter.
    blocks = load_blocks(CONVERTED, SOURCE["generali-assistance"])

    after = {
        a.text: b.is_heading for a, b in pairwise(blocks) if re.match(r"Rozdział \d+$", a.text)
    }

    assert len(after) == 40
    assert [chapter for chapter, title in after.items() if not title] == []
