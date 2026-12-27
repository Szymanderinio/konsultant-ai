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
