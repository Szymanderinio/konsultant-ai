"""The golden-set rules: evidence matches the kind, counts match M1, quotes are on their page."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from konsultant_ai.evaluation.golden import GoldenItem, quote_problems, set_problems

QUOTE = "Odpowiedzialność Allianz obejmuje szkody powstałe podczas postoju pojazdu."


def item(n: int, lang: str = "pl", kind: str = "answerable", **fields: object) -> GoldenItem:
    evidence: dict[str, object] = (
        {"document": "allianz-ac", "page": 3, "quote": QUOTE} if kind == "answerable" else {}
    )
    data: dict[str, object] = {
        "id": f"q{n:03d}",
        "lang": lang,
        "kind": kind,
        "question": "Czy AC obejmuje szkodę na parkingu?",
        "answer": "Tak, szkody podczas postoju są objęte.",
        **evidence,
        **fields,
    }
    return GoldenItem.model_validate(data)


def full_set() -> list[GoldenItem]:
    pl = [item(n) for n in range(1, 61)]
    en = [item(n, lang="en") for n in range(61, 76)]
    unanswerable = [item(n, kind="unanswerable") for n in range(76, 91)]
    return pl + en + unanswerable


def test_an_answerable_item_without_a_quote_is_refused() -> None:
    with pytest.raises(ValidationError, match="needs document, page and quote"):
        item(1, quote=None)


def test_an_unanswerable_item_with_evidence_is_refused() -> None:
    with pytest.raises(ValidationError, match="has no document, page or quote"):
        item(1, kind="unanswerable", document="allianz-ac", page=1, quote=QUOTE)


def test_the_m1_counts_pass_and_a_missing_item_is_named() -> None:
    assert set_problems(full_set(), {"allianz-ac": 11}) == []

    assert set_problems(full_set()[1:], {"allianz-ac": 11}) == [
        "pl answerable: 59 items, required 60"
    ]


def test_duplicate_ids_unknown_documents_and_missing_pages_are_named() -> None:
    items = full_set()
    items[1] = item(1)
    items[2] = item(3, document="nope")
    items[3] = item(4, page=12)

    assert set_problems(items, {"allianz-ac": 11}) == [
        "q001: duplicate id",
        "q003: unknown document nope",
        "q004: page 12 past the end of allianz-ac",
    ]


def test_a_quote_is_found_across_line_breaks_but_not_on_another_page(tmp_path: Path) -> None:
    page3 = "Odpowiedzialność Allianz obejmuje\nszkody powstałe podczas\u00ad postoju pojazdu."
    (tmp_path / "allianz-ac.pages.json").write_text(json.dumps({"3": page3, "4": "inna treść"}))

    assert quote_problems([item(1)], tmp_path) == []
    assert quote_problems([item(2, page=4)], tmp_path) == [
        "q002: quote not found on page 4 of allianz-ac"
    ]
