"""Three ways to cut a document into chunks: by size, by paragraph, by heading.

The search returns chunks, and the model that writes the answer sees only the first five: an answer
cut in two is lost even when the search works. The overlap repeats the end of a chunk at the start
of the next one, so a short passage at the cut is whole in one of them (decision 0010).

All three use one rule, `_pack`: take pieces until the next one does not fit. They differ in what a
piece is: a word, a paragraph, or a paragraph within one section.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from itertools import accumulate, pairwise, takewhile

from konsultant_ai.corpus.blocks import CHAPTER_NUMBER, Block

MAX_TOKENS = 450
OVERLAP = 90

# "§ 12. Wariant Plus", "Rozdział 3", "ROZDZIAŁ II"; the title can come first: "Zakres § 3"
CHAPTER = re.compile(r"^(§ ?\d|rozdział \w)|§ ?\d+$", re.IGNORECASE)
SUBSECTION = re.compile(r"\d+\. ")  # "1. Holowanie pojazdu", inside a chapter of Generali
PART = re.compile(r"ROZDZIAŁ [IVX]+\b")  # one insurance of the PZU terms, many chapters
VARIANT = re.compile(r"WARIANT\b")  # one variant of UNIQA, inside a chapter
END_OF_ITEM = re.compile(r"([.,;:!?)]|\b(lub|albo|oraz|i))$")

type CountTokens = Callable[[str], int]
type Chunker = Callable[[list[Block], int, int, CountTokens], list[str]]


@dataclass(frozen=True, slots=True)
class Chunk:
    """`variant` is the variant or the insurance that a heading names for the chunk.

    It is kept beside the text: in the searched text it pushes out the paragraph that says who can
    buy the variant (decision 0010).
    `pages` says where the text of each page starts: ((0, 4), (310, 5)) is page 4 for the first 310
    characters. A citation needs the page of the quote, and a chunk can begin on the page before.
    `title` is where the text begins after the title of its chapter. Most chunks come from the
    middle of a chapter, where the document has no title: a quote starts after it.
    `items` says where each paragraph, list item and table row after the first one starts: the text
    alone does not show where one condition ends and the next begins.
    """

    document: str
    text: str
    variant: str = ""
    pages: tuple[tuple[int, int], ...] = ()
    title: int = 0
    items: tuple[int, ...] = ()

    def page_at(self, position: int) -> int:
        return [page for start, page in self.pages if start <= position][-1]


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
    """The chunks of the best way of cutting (`by_heading`), with all that a quote needs."""
    return [
        Chunk(
            document,
            _text([*title, *pieces]),
            variant,
            _pages([*title, *pieces]),
            len(_text(title)) + 1 if title and pieces else 0,
            _items(title, pieces),
        )
        for document, blocks in documents.items()
        for title, pieces, variant in _with_variants(blocks, MAX_TOKENS, overlap, count)
    ]


def by_size(blocks: list[Block], size: int, overlap: int, count: CountTokens) -> list[str]:
    """Chunks of `size` tokens, blind to headings and paragraphs."""
    return [_text(pieces) for pieces in _pack(_words(blocks), size, overlap, count)]


def by_paragraph(blocks: list[Block], size: int, overlap: int, count: CountTokens) -> list[str]:
    """Whole neighbouring paragraphs; only a paragraph longer than a chunk is cut, by size."""
    return [_text(pieces) for pieces in _paragraphs(blocks, size, overlap, count)]


def by_heading(blocks: list[Block], size: int, overlap: int, count: CountTokens) -> list[str]:
    """Like `by_paragraph`, but a chunk never holds text from two sections and starts with the title
    of its chapter: "tow up to 650 km" alone does not say for which variant (decision 0010)."""
    return [
        _text([*title, *pieces])
        for title, pieces, _ in _with_variants(blocks, size, overlap, count)
    ]


def _paragraphs(
    blocks: list[Block], size: int, overlap: int, count: CountTokens
) -> list[list[Block]]:
    pieces: list[Block] = []
    for block in blocks:
        if count(block.text) <= size:
            pieces.append(block)
        else:
            parts = _pack(_words([block]), size, overlap, count)
            pieces += [replace(block, text=_text(part)) for part in parts]
    return _pack(pieces, size, overlap, count)


def _with_variants(
    blocks: list[Block], size: int, overlap: int, count: CountTokens
) -> list[tuple[list[Block], list[Block], str]]:
    """The title, the text and the variant of each chunk."""
    chunks: list[tuple[list[Block], list[Block], str]] = []
    title: list[Block] = []
    part = variant = ""
    for section in _sections(blocks):
        text = section
        headings = [block.text for block in takewhile(lambda block: block.is_heading, section)]
        if any(CHAPTER.search(heading) for heading in headings):
            own = len(_title(headings))
            title, text = section[:own], section[own:]
            part = _name(headings, PART) or part
            variant = part
        variant = _name(headings, VARIANT) or variant
        room = size - count(_text(title))
        cut_text = _paragraphs(text, room, min(overlap, room - 1), count)
        chunks += [(title, pieces, variant) for pieces in cut_text or [[]]]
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


def _words(blocks: list[Block]) -> list[Block]:
    return [replace(block, text=word) for block in blocks for word in block.text.split()]


def _text(pieces: list[Block]) -> str:
    return " ".join(piece.text for piece in pieces)


def _items(title: list[Block], pieces: list[Block]) -> tuple[int, ...]:
    """Where each piece after the first starts in `_text([*title, *pieces])`."""
    lengths = (len(piece.text) + 1 for piece in [*title, *pieces][:-1])
    starts = tuple(accumulate(lengths))[len(title) :]
    neighbours = zip(starts, pairwise(pieces), strict=True)
    return tuple(start for start, (left, right) in neighbours if not _goes_on(left, right))


def _goes_on(left: Block, right: Block) -> bool:
    """The reader of the PDF starts a new block where a sentence crosses a column or a page."""
    apart = left.is_heading or "|" in left.text + right.text  # a heading is always the first piece
    return not apart and right.text[:1].islower() and not END_OF_ITEM.search(left.text.rstrip())


def _pages(pieces: list[Block]) -> tuple[tuple[int, int], ...]:
    """Where the text of each page starts in `_text(pieces)`."""
    starts: list[tuple[int, int]] = []
    position = 0
    for piece in pieces:
        if not starts or starts[-1][1] != piece.page:
            starts.append((position, piece.page))
        position += len(piece.text) + 1
    return tuple(starts)


def _pack(pieces: list[Block], size: int, overlap: int, count: CountTokens) -> list[list[Block]]:
    if overlap >= size:
        raise ValueError(f"overlap {overlap} must be smaller than the chunk size {size}")
    costs = [count(piece.text) for piece in pieces]
    if costs and max(costs) > size:
        raise ValueError(f"a word of {max(costs)} tokens does not fit in a chunk of {size}")
    chunks: list[list[Block]] = []
    start = end = 0
    while end < len(pieces):
        used = sum(costs[start:end])
        while end < len(pieces) and used + costs[end] <= size:
            used += costs[end]
            end += 1
        chunks.append(pieces[start:end])
        start = end
        if end == len(pieces):
            break
        # Step back over the last pieces while they fit in the overlap and leave room for the next
        # piece: a chunk with nothing new would only take a place in the results.
        room = min(overlap, size - costs[end])
        while start > 0 and sum(costs[start - 1 : end]) <= room:
            start -= 1
    return chunks
