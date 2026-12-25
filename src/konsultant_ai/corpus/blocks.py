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
    """The text of the pages; headers and footers that repeat on every page are left out."""
    items = cast(list[dict[str, str]], docling_doc.get("texts", []))
    return [
        Block(text=item["text"], is_heading=item["label"] == "section_header")
        for item in items
        if item["content_layer"] == "body"
    ]


def load_blocks(converted: Path, doc_id: str) -> list[Block]:
    text = (converted / f"{doc_id}.json").read_text(encoding="utf-8")
    return blocks_of(cast(dict[str, object], json.loads(text)))
