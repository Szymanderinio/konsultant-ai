"""The headings, paragraphs and table rows of a converted document, in reading order.

They come from Docling's JSON, not from its Markdown: the Markdown puts the number of a list item
("- 1)") inside a sentence that goes over into the list (decision 0010).
"""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from konsultant_ai.corpus.sources import Source
from konsultant_ai.corpus.tables import table_rows

# A soft hyphen cuts a word in two, the bell character is the bullet of a list item (both PZU).
INVISIBLE = re.compile("\xad ?|\x07")
# Docling takes 32 of these lines for plain text (PZU and Generali).
CHAPTER_NUMBER = re.compile(r"§ ?\d+|Rozdział \d+")
# The line after "ROZDZIAŁ III" is its title; Docling takes two of the ten for plain text (PZU).
PART_NUMBER = re.compile(r"ROZDZIAŁ [IVX]+")


@dataclass(frozen=True, slots=True)
class Block:
    """A heading, a paragraph, one list item or one table row."""

    text: str
    is_heading: bool
    page: int


def blocks_of(
    docling_doc: dict[str, object], skipped_table_pages: tuple[int, ...] = ()
) -> list[Block]:
    """The text of the pages, without what repeats on every page: headers, footers, page numbers."""
    texts = _down_the_page(
        item
        for item in cast(list[dict[str, object]], docling_doc.get("texts", []))
        if item["content_layer"] == "body" and not _is_page_number(item)
    )
    rows_before: dict[int, list[Block]] = {}
    for table in cast(list[dict[str, object]], docling_doc.get("tables", [])):
        if page_of(table) not in skipped_table_pages:
            page = page_of(table)
            rows = [Block(text=row, is_heading=False, page=page) for row in table_rows(table)]
            rows_before.setdefault(_place(table, texts), []).extend(rows)
    blocks: list[Block] = []
    for index, item in enumerate(texts):
        blocks += rows_before.get(index, [])
        text = INVISIBLE.sub("", cast(str, item["text"]))
        is_heading = (
            item["label"] == "section_header"
            or CHAPTER_NUMBER.fullmatch(text) is not None
            or (bool(blocks) and PART_NUMBER.fullmatch(blocks[-1].text) is not None)
        )
        blocks.append(Block(text=text, is_heading=is_heading, page=page_of(item)))
    return blocks + rows_before.get(len(texts), [])


def page_of(item: dict[str, object]) -> int:
    """No text and no table of the six documents goes over a page break (counted 2026-12-28)."""
    return cast(int, cast(list[dict[str, object]], item["prov"])[0]["page_no"])


def _down_the_page(texts: Iterable[dict[str, object]]) -> list[dict[str, object]]:
    """Docling's order, but never back up a column: a text goes before the lower ones it came after.

    Docling puts nine chapter numbers of the Generali terms after the chapter. The number is centred
    and the title beside it is short: they share no column, but both share one with the text below.
    """
    ordered: list[dict[str, object]] = []
    for text in texts:
        place, moved = len(ordered), [text]
        for index in range(len(ordered) - 1, -1, -1):
            other = ordered[index]
            if page_of(other) != page_of(text):
                break
            if _top(other) < _top(text) and any(_share_a_column(other, one) for one in moved):
                place = index
                moved.append(other)
        ordered.insert(place, text)
    return ordered


def _place(table: dict[str, object], texts: list[dict[str, object]]) -> int:
    """How many texts come before the table: up to the one right above it in its column.

    Docling's own order puts a table after the whole list it interrupts, so the percentages of one
    point would be read as those of another.
    """
    page = page_of(table)
    above = [
        (_top(text), index)
        for index, text in enumerate(texts)
        if page_of(text) == page and _top(text) > _top(table) and _share_a_column(text, table)
    ]
    if above:
        return min(above)[1] + 1
    return sum(page_of(text) < page for text in texts)


def _share_a_column(one: dict[str, object], other: dict[str, object]) -> bool:
    return _box(one)["l"] < _box(other)["r"] and _box(other)["l"] < _box(one)["r"]


def _top(item: dict[str, object]) -> float:
    return _box(item)["t"]


def _box(item: dict[str, object]) -> dict[str, float]:
    """Where the item is on its page, measured from the bottom: the top is larger."""
    return cast(dict[str, float], cast(list[dict[str, object]], item["prov"])[0]["bbox"])


def _is_page_number(item: dict[str, object]) -> bool:
    """Docling took the page numbers of two documents for text, page 10 as a "1" and a "0"."""
    text = cast(str, item["text"]).strip()
    pages = {str(prov["page_no"]) for prov in cast(list[dict[str, object]], item["prov"])}
    return text.isdigit() and any(text in page for page in pages)


def load_blocks(converted: Path, source: Source) -> list[Block]:
    path = converted / f"{source.id}.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run `make corpus`")
    doc = cast(dict[str, object], json.loads(path.read_text(encoding="utf-8")))
    blocks = blocks_of(doc, source.skipped_table_pages)
    if not blocks:
        # An empty document would only lower the results, and nothing would fail.
        raise ValueError(f"{source.id} has no text: delete {path} and run `make corpus`")
    return blocks
