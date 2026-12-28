"""The golden set: questions with the document, page and verbatim quote that answer them.

An item points at a quote, not at a chunk id: every chunking strategy cuts differently, and a chunk
"hits" when it contains the quote, so one golden set compares all of them (docs/spec.md, M1).
Unanswerable items have no document; the right behaviour for them is a hand-off.
`insurer` is the customer's insurer: retrieval searches only that insurer's documents plus the
shared OC statute, as a contact centre serves one company's knowledge base (decision 0008). It is
empty when the answer is the same for every insurer (the statute) and for unanswerable items.
`variant` is the variant or the insurance the question names, written as in `Chunk.variant`: UNIQA
repeats the same sentence under several variants, and only the one of the customer is the answer.
"""

import json
import re
from collections import Counter
from pathlib import Path
from typing import ClassVar, Literal, Self, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from konsultant_ai.corpus.build import ROOT
from konsultant_ai.corpus.sources import Source

GOLDEN = ROOT / "eval" / "golden.jsonl"

# (language, kind) -> items: the acceptance criterion of M1, and from M3 6 questions about tables
# and 41 about variants.
REQUIRED_COUNTS: dict[tuple[str, str], int] = {
    ("pl", "answerable"): 107,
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
    insurer: str | None = None
    variant: str | None = None

    @model_validator(mode="after")
    def _evidence_matches_kind(self) -> Self:
        evidence = (self.document, self.page, self.quote)
        if self.kind == "answerable" and None in evidence:
            raise ValueError("an answerable item needs document, page and quote")
        if self.kind == "unanswerable" and any(e is not None for e in evidence):
            raise ValueError("an unanswerable item has no document, page or quote")
        if self.kind == "unanswerable" and self.insurer is not None:
            raise ValueError("an unanswerable item names no insurer")
        return self


def load_golden(path: Path) -> list[GoldenItem]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [GoldenItem.model_validate_json(line) for line in lines if line.strip()]


def search_scope(item: GoldenItem, sources: list[Source]) -> set[str]:
    """The documents retrieval may search for this item: its insurer's plus the shared ones."""
    insurers = {s.publisher for s in sources if s.scope != "oc"}
    if item.insurer is None:
        return {s.id for s in sources}
    return {s.id for s in sources if s.publisher == item.insurer or s.publisher not in insurers}


def set_problems(items: list[GoldenItem], sources: list[Source]) -> list[str]:
    """Counts, unique ids, existing pages, and an insurer that matches the cited document."""
    documents = {s.id: s for s in sources}
    found: list[str] = []
    counts = Counter((i.lang, i.kind) for i in items)
    for key, required in REQUIRED_COUNTS.items():
        if counts[key] != required:
            found.append(f"{key[0]} {key[1]}: {counts[key]} items, required {required}")
    extra = sorted(set(counts) - set(REQUIRED_COUNTS))
    found += [f"{lang} {kind}: not part of the set" for lang, kind in extra]
    ids = Counter(i.id for i in items)
    found += [f"{item_id}: duplicate id" for item_id, n in sorted(ids.items()) if n > 1]
    publishers = {s.publisher for s in sources}
    for item in items:
        if item.insurer is not None and item.insurer not in publishers:
            found.append(f"{item.id}: unknown insurer {item.insurer}")
        if item.document is None or item.page is None:
            continue
        if item.document not in documents:
            found.append(f"{item.id}: unknown document {item.document}")
            continue
        if item.page > documents[item.document].pages:
            found.append(f"{item.id}: page {item.page} past the end of {item.document}")
        cited = documents[item.document]
        if item.insurer is None and cited.scope != "oc":
            found.append(f"{item.id}: cites {cited.publisher} terms but names no insurer")
        elif item.document not in search_scope(item, sources):
            found.append(f"{item.id}: {item.document} is outside the scope of {item.insurer}")
    return found


def normalize(text: str) -> str:
    """Compare text as words: PDF line and page breaks, soft hyphens, bullet control characters
    (\x07 in the PZU terms) and quote styles do not count. Numbers, commas and case do."""
    text = (
        re.sub(r"[\x00-\x08\x0e-\x1f\x7f\u00ad]", "", text)
        .replace("„", '"')
        .replace("”", '"')
        .replace("“", '"')
    )
    return re.sub(r"\s+", " ", text).strip()


def quote_problems(items: list[GoldenItem], converted: Path) -> list[str]:
    """Every quote must occur, as words, on its page of the converted document."""
    return [
        f"{item.id}: quote not found on page {item.page} of {item.document}"
        for item in quotes_not_found(items, converted)
    ]


def quotes_not_found(items: list[GoldenItem], converted: Path) -> list[GoldenItem]:
    found: list[GoldenItem] = []
    pages_by_doc: dict[str, dict[str, str]] = {}
    for item in items:
        if item.document is None or item.page is None or item.quote is None:
            continue
        if item.document not in pages_by_doc:
            path = converted / f"{item.document}.pages.json"
            pages_by_doc[item.document] = cast(
                dict[str, str], json.loads(path.read_text(encoding="utf-8"))
            )
        page_text = pages_by_doc[item.document].get(str(item.page), "")
        if normalize(item.quote) not in normalize(page_text):
            found.append(item)
    return found
