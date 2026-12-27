"""Three ways to cut a document into chunks: by size, by paragraph, by heading.

The search returns chunks, and the model that writes the answer sees only the first five: an answer
cut in two is lost even when the search works. The overlap repeats the end of a chunk at the start
of the next one, so a short passage at the cut is whole in one of them (decision 0010).

All three use one rule, `_pack`: take pieces until the next one does not fit. They differ in what a
piece is: a word, a paragraph, or a paragraph within one section.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from itertools import takewhile

from konsultant_ai.corpus.blocks import Block

MAX_TOKENS = 450
OVERLAP = 90

# "§ 12. Wariant Plus", "Rozdział 3" and "ROZDZIAŁ II", or the title before the number: "Zakres § 3"
CHAPTER = re.compile(r"^(§ ?\d|rozdział \w)|§ ?\d+$", re.IGNORECASE)

type CountTokens = Callable[[str], int]
type Chunker = Callable[[list[Block], int, int, CountTokens], list[str]]


@dataclass(frozen=True, slots=True)
class Chunk:
    document: str
    text: str


def cut(
    documents: dict[str, list[Block]], chunker: Chunker, overlap: int, count: CountTokens
) -> list[Chunk]:
    """Every document cut on its own: a chunk never holds text from two of them."""
    return [
        Chunk(document, text)
        for document, blocks in documents.items()
        for text in chunker(blocks, MAX_TOKENS, overlap, count)
    ]


def by_size(blocks: list[Block], size: int, overlap: int, count: CountTokens) -> list[str]:
    """Chunks of `size` tokens, blind to headings and paragraphs."""
    words = " ".join(block.text for block in blocks).split()
    return _pack(words, size, overlap, count)


def by_paragraph(blocks: list[Block], size: int, overlap: int, count: CountTokens) -> list[str]:
    """Whole neighbouring paragraphs; only a paragraph longer than a chunk is cut, by size."""
    pieces: list[str] = []
    for block in blocks:
        fits = count(block.text) <= size
        pieces += [block.text] if fits else _pack(block.text.split(), size, overlap, count)
    return _pack(pieces, size, overlap, count)


def by_heading(blocks: list[Block], size: int, overlap: int, count: CountTokens) -> list[str]:
    """Like `by_paragraph`, but a chunk never holds text from two sections and starts with the title
    of its chapter: "tow up to 650 km" alone does not say for which variant (decision 0010)."""
    chunks: list[str] = []
    title = ""
    for section in _sections(blocks):
        text = section
        headings = [block.text for block in takewhile(lambda block: block.is_heading, section)]
        if any(CHAPTER.search(heading) for heading in headings):
            title, text = " ".join(headings), section[len(headings) :]
        room = size - count(title)
        cut_text = by_paragraph(text, room, min(overlap, room - 1), count)
        chunks += [f"{title} {chunk}".strip() for chunk in cut_text or [""]]
    return chunks


CHUNKERS: dict[str, Chunker] = {
    "size": by_size,
    "paragraph": by_paragraph,
    "heading": by_heading,
}


def _sections(blocks: list[Block]) -> list[list[Block]]:
    """A heading starts a section, unless only headings came before it: a chapter title stays with
    its first section."""
    sections: list[list[Block]] = []
    for block in blocks:
        in_text = bool(sections) and not all(b.is_heading for b in sections[-1])
        if not sections or (block.is_heading and in_text):
            sections.append([])
        sections[-1].append(block)
    return sections


def _pack(pieces: list[str], size: int, overlap: int, count: CountTokens) -> list[str]:
    if overlap >= size:
        raise ValueError(f"overlap {overlap} must be smaller than the chunk size {size}")
    costs = [count(piece) for piece in pieces]
    if costs and max(costs) > size:
        raise ValueError(f"a word of {max(costs)} tokens does not fit in a chunk of {size}")
    chunks: list[str] = []
    start = end = 0
    while end < len(pieces):
        used = sum(costs[start:end])
        while end < len(pieces) and used + costs[end] <= size:
            used += costs[end]
            end += 1
        chunks.append(" ".join(pieces[start:end]))
        start = end
        if end == len(pieces):
            break
        # Step back over the last pieces while they fit in the overlap and leave room for the next
        # piece: a chunk with nothing new would only take a place in the results.
        room = min(overlap, size - costs[end])
        while start > 0 and sum(costs[start - 1 : end]) <= room:
            start -= 1
    return chunks
