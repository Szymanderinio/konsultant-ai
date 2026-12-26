"""The headings and paragraphs of a converted document, in reading order.

They come from Docling's JSON, not from its Markdown: the Markdown puts the number of a list item
("- 1)") inside a sentence that goes over into the list (decision 0010).
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import cast


@dataclass(frozen=True, slots=True)
class Block:
    """A heading, a paragraph or one list item."""

    text: str
    is_heading: bool


def blocks_of(docling_doc: dict[str, object]) -> list[Block]:
    """The text of the pages, without what repeats on every page: headers, footers, page numbers."""
    items = cast(list[dict[str, object]], docling_doc.get("texts", []))
    return [
        Block(text=cast(str, item["text"]), is_heading=item["label"] == "section_header")
        for item in items
        if item["content_layer"] == "body" and not _is_page_number(item)
    ]


def _is_page_number(item: dict[str, object]) -> bool:
    """Docling took the page numbers of two documents for text, page 10 as a "1" and a "0"."""
    text = cast(str, item["text"]).strip()
    pages = {str(prov["page_no"]) for prov in cast(list[dict[str, object]], item["prov"])}
    return text.isdigit() and any(text in page for page in pages)


def load_blocks(converted: Path, doc_id: str) -> list[Block]:
    path = converted / f"{doc_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing: run `make corpus`")
    blocks = blocks_of(cast(dict[str, object], json.loads(path.read_text(encoding="utf-8"))))
    if not blocks:
        # An empty document would only lower the results, and nothing would fail.
        raise ValueError(f"{doc_id} has no text: delete {path} and run `make corpus`")
    return blocks
