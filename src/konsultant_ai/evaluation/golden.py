"""The golden set: questions with the document, page and verbatim quote that answer them.

An item points at a quote, not at a chunk id: every chunking strategy cuts differently, and a chunk
"hits" when it contains the quote, so one golden set compares all of them (docs/spec.md, M1).
Unanswerable items have no document; the right behaviour for them is a hand-off.
"""

import json
import re
from collections import Counter
from pathlib import Path
from typing import ClassVar, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The M1 acceptance criterion: (language, kind) -> how many items.
REQUIRED_COUNTS: dict[tuple[str, str], int] = {
    ("pl", "answerable"): 60,
    ("en", "answerable"): 15,
    ("pl", "unanswerable"): 15,
}


class GoldenItem(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^q\d{3}$")
    lang: Literal["pl", "en"]
    kind: Literal["answerable", "unanswerable"]
    question: str = Field(min_length=10)
    document: str | None = None
    page: int | None = Field(default=None, gt=0)
    quote: str | None = Field(default=None, min_length=20)
    answer: str = Field(min_length=10)

    @model_validator(mode="after")
    def _evidence_matches_kind(self) -> Self:
        evidence = (self.document, self.page, self.quote)
        if self.kind == "answerable" and None in evidence:
            raise ValueError("an answerable item needs document, page and quote")
        if self.kind == "unanswerable" and any(e is not None for e in evidence):
            raise ValueError("an unanswerable item has no document, page or quote")
        return self


def load_golden(path: Path) -> list[GoldenItem]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [GoldenItem.model_validate_json(line) for line in lines if line.strip()]


def set_problems(items: list[GoldenItem], documents: dict[str, int]) -> list[str]:
    """Counts, unique ids and existing pages; `documents` maps a document id to its page count."""
    found: list[str] = []
    counts = Counter((i.lang, i.kind) for i in items)
    for key, required in REQUIRED_COUNTS.items():
        if counts[key] != required:
            found.append(f"{key[0]} {key[1]}: {counts[key]} items, required {required}")
    extra = sorted(set(counts) - set(REQUIRED_COUNTS))
    found += [f"{lang} {kind}: not part of the set" for lang, kind in extra]
    ids = Counter(i.id for i in items)
    found += [f"{item_id}: duplicate id" for item_id, n in sorted(ids.items()) if n > 1]
    for item in items:
        if item.document is None or item.page is None:
            continue
        if item.document not in documents:
            found.append(f"{item.id}: unknown document {item.document}")
        elif item.page > documents[item.document]:
            found.append(f"{item.id}: page {item.page} past the end of {item.document}")
    return found


def normalize(text: str) -> str:
    """Compare text as words: PDF line breaks, soft hyphens and quote styles do not count."""
    text = text.replace("\u00ad", "").replace("„", '"').replace("”", '"').replace("“", '"')
    return re.sub(r"\s+", " ", text).strip()


def quote_problems(items: list[GoldenItem], converted: Path) -> list[str]:
    """Every quote must occur, as words, on its page of the converted document."""
    found: list[str] = []
    pages_by_doc: dict[str, dict[str, str]] = {}
    for item in items:
        if item.document is None or item.page is None or item.quote is None:
            continue
        if item.document not in pages_by_doc:
            path = converted / f"{item.document}.pages.json"
            pages_by_doc[item.document] = cast(dict[str, str], json.loads(path.read_text()))
        page_text = pages_by_doc[item.document].get(str(item.page), "")
        if normalize(item.quote) not in normalize(page_text):
            found.append(f"{item.id}: quote not found on page {item.page} of {item.document}")
    return found
