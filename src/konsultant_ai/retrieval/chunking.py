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

from konsultant_ai.corpus.blocks import CHAPTER_NUMBER, Block

MAX_TOKENS = 450
OVERLAP = 90

# "§ 12. Wariant Plus", "Rozdział 3", "ROZDZIAŁ II"; the title can come first: "Zakres § 3"
CHAPTER = re.compile(r"^(§ ?\d|rozdział \w)|§ ?\d+$", re.IGNORECASE)
SUBSECTION = re.compile(r"\d+\. ")  # "1. Holowanie pojazdu", inside a chapter of Generali
PART = re.compile(r"ROZDZIAŁ [IVX]+\b")  # one insurance of the PZU terms, many chapters
VARIANT = re.compile(r"WARIANT\b")  # one variant of UNIQA, inside a chapter

type CountTokens = Callable[[str], int]
type Chunker = Callable[[list[Block], int, int, CountTokens], list[str]]


@dataclass(frozen=True, slots=True)
class Chunk:
    """`variant` is the variant or the insurance that a heading names for the chunk.

    It is kept beside the text: in the searched text it pushes out the paragraph that says who can
    buy the variant (decision 0010).
    """

    document: str
    text: str
    variant: str = ""


def cut(
    documents: dict[str, list[Block]], chunker: Chunker, overlap: int, count: CountTokens
) -> list[Chunk]:
    """Every document cut on its own: a chunk never holds text from two of them."""
    return [
        Chunk(document, text)
        for document, blocks in documents.items()
        for text in chunker(blocks, MAX_TOKENS, overlap, count)
    ]


def chunks_to_index(
    documents: dict[str, list[Block]], count: CountTokens, overlap: int = OVERLAP
) -> list[Chunk]:
    """The chunks of the best way of cutting (`by_heading`), each with its variant."""
    return [
        Chunk(document, text, variant)
        for document, blocks in documents.items()
        for text, variant in _with_variants(blocks, MAX_TOKENS, overlap, count)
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
    return [text for text, _ in _with_variants(blocks, size, overlap, count)]


def _with_variants(
    blocks: list[Block], size: int, overlap: int, count: CountTokens
) -> list[tuple[str, str]]:
    chunks: list[tuple[str, str]] = []
    title = part = variant = ""
    for section in _sections(blocks):
        text = section
        headings = [block.text for block in takewhile(lambda block: block.is_heading, section)]
        if any(CHAPTER.search(heading) for heading in headings):
            own = _title(headings)
            title, text = " ".join(own), section[len(own) :]
            part = _name(headings, PART) or part
            variant = part
        variant = _name(headings, VARIANT) or variant
        room = size - count(title)
        cut_text = by_paragraph(text, room, min(overlap, room - 1), count)
        chunks += [(f"{title} {chunk}".strip(), variant) for chunk in cut_text or [""]]
    return chunks


def _title(headings: list[str]) -> list[str]:
    """The headings of the chapter itself. Its first subsection has a heading right after them, and
    in the title it would tell every chunk of the chapter that it is about that subsection."""
    number = max(n for n, heading in enumerate(headings) if CHAPTER.search(heading)) + 1
    if "§" in headings[number - 1]:  # its title is before the number or in the same line
        return headings[:number]
    after = takewhile(lambda heading: not SUBSECTION.match(heading), headings[number:])
    return [*headings[:number], *after]


def _name(headings: list[str], pattern: re.Pattern[str]) -> str:
    """The headings without the number of the chapter, when one of them matches the pattern."""
    if not any(pattern.match(heading) for heading in headings):
        return ""
    return " ".join(heading for heading in headings if not CHAPTER_NUMBER.fullmatch(heading))


CHUNKERS: dict[str, Chunker] = {
    "size": by_size,
    "paragraph": by_paragraph,
    "heading": by_heading,
}


def _sections(blocks: list[Block]) -> list[list[Block]]:
    """A heading starts a section, unless only headings came before it: a chapter title stays with
    its first section. A chapter with no text, "(pominięty)", ends where the next one starts."""
    sections: list[list[Block]] = []
    for block in blocks:
        in_text = bool(sections) and not all(b.is_heading for b in sections[-1])
        next_chapter = bool(sections) and _is_chapter(block) and any(map(_is_chapter, sections[-1]))
        if not sections or next_chapter or (block.is_heading and in_text):
            sections.append([])
        sections[-1].append(block)
    return sections


def _is_chapter(block: Block) -> bool:
    return CHAPTER_NUMBER.fullmatch(block.text) is not None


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
