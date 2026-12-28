"""The golden-set rules: evidence matches the kind, counts match M1, quotes are on their page."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation.golden import (
    GoldenItem,
    normalize,
    quote_problems,
    search_scope,
    set_problems,
)

QUOTE = "Odpowiedzialność Allianz obejmuje szkody powstałe podczas postoju pojazdu."


def source(doc_id: str, publisher: str, scope: str, pages: int = 11) -> Source:
    return Source.model_validate({
        "id": doc_id, "scope": scope, "publisher": publisher, "title": "T",
        "url": "https://example.com/x.pdf", "sha256": "0" * 64, "pages": pages,
    })  # fmt: skip


SOURCES = [
    source("oc-ustawa", "Sejm RP", "oc", pages=56),
    source("allianz-ac", "Allianz", "ac"),
    source("allianz-assistance", "Allianz", "assistance"),
    source("pzu-auto", "PZU", "ac", pages=28),
]


def item(n: int, lang: str = "pl", kind: str = "answerable", **fields: object) -> GoldenItem:
    evidence: dict[str, object] = (
        {"document": "allianz-ac", "page": 3, "quote": QUOTE, "insurer": "Allianz"}
        if kind == "answerable"
        else {}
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
    pl = [item(n) for n in range(1, 108)]
    en = [item(n, lang="en") for n in range(108, 123)]
    unanswerable = [item(n, kind="unanswerable") for n in range(123, 138)]
    return pl + en + unanswerable


@pytest.mark.parametrize("missing", ["document", "page", "quote"])
def test_an_answerable_item_without_its_evidence_is_refused(missing: str) -> None:
    with pytest.raises(ValidationError, match="needs document, page and quote"):
        GoldenItem.model_validate({**item(1).model_dump(), missing: None})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", "1"),
        ("page", 0),
        ("question", "Kradzież?"),
        ("quote", "zgłoś kradzież"),
        ("answer", "Tak."),
        ("insuer", "Allianz"),
    ],
)
def test_an_item_with_a_malformed_or_unknown_field_is_refused(field: str, value: object) -> None:
    with pytest.raises(ValidationError, match=field):
        GoldenItem.model_validate({**item(1).model_dump(), field: value})


def test_an_unanswerable_item_with_an_insurer_is_refused() -> None:
    with pytest.raises(ValidationError, match="names no insurer"):
        item(1, kind="unanswerable", insurer="PZU")


def test_an_unanswerable_item_with_evidence_is_refused() -> None:
    with pytest.raises(ValidationError, match="has no document, page or quote"):
        item(1, kind="unanswerable", document="allianz-ac", page=1, quote=QUOTE)


def test_the_m1_counts_pass_and_a_missing_item_is_named() -> None:
    assert set_problems(full_set(), SOURCES) == []

    assert set_problems(full_set()[1:], SOURCES) == ["pl answerable: 106 items, required 107"]


def test_an_item_of_a_kind_outside_the_set_is_named() -> None:
    extra = item(138, lang="en", kind="unanswerable")
    assert set_problems([*full_set(), extra], SOURCES) == ["en unanswerable: not part of the set"]


@pytest.mark.parametrize(
    ("quote", "page"),
    [
        ("w ciągu 48 godzin od kradzieży", "w ciągu 24 godzin od kradzieży"),
        ("do 500 zł bez udziału własnego", "do 500 zł, bez udziału własnego"),
        ("Allianz nie pokrywa kosztów", "allianz nie pokrywa kosztów"),
    ],
)
def test_a_quote_with_another_number_comma_or_case_is_not_the_same(quote: str, page: str) -> None:
    assert normalize(quote) not in normalize(page)


def test_a_page_break_between_words_counts_as_a_space() -> None:
    assert normalize("szkoda\x0ccałkowita") == "szkoda całkowita"


def test_the_style_of_quotation_marks_does_not_count() -> None:
    assert normalize("„szkoda”") == normalize("“szkoda”") == '"szkoda"'


def test_duplicate_ids_unknown_documents_and_missing_pages_are_named() -> None:
    items = full_set()
    items[1] = item(1)
    items[2] = item(3, document="nope")
    items[3] = item(4, page=12)

    assert set_problems(items, SOURCES) == [
        "q001: duplicate id",
        "q003: unknown document nope",
        "q004: page 12 past the end of allianz-ac",
    ]


def test_a_quote_is_found_across_line_breaks_but_not_on_another_page(tmp_path: Path) -> None:
    page3 = "Odpowiedzialność Allianz \x07obejmuje\nszkody powstałe podczas\u00ad postoju pojazdu."
    (tmp_path / "allianz-ac.pages.json").write_text(json.dumps({"3": page3, "4": "inna treść"}))

    assert quote_problems([item(1)], tmp_path) == []
    assert quote_problems([item(2, page=4)], tmp_path) == [
        "q002: quote not found on page 4 of allianz-ac"
    ]


def test_an_insurer_question_searches_its_insurer_and_the_shared_statute() -> None:
    assert search_scope(item(1), SOURCES) == {"oc-ustawa", "allianz-ac", "allianz-assistance"}
    statute = item(2, document="oc-ustawa", page=7, insurer=None)
    assert search_scope(statute, SOURCES) == {s.id for s in SOURCES}


def test_insurer_terms_need_the_insurer_and_it_must_match_the_document() -> None:
    items = full_set()
    items[0] = item(1, insurer=None)
    items[1] = item(2, insurer="PZU")
    items[2] = item(3, insurer="Warta")

    assert set_problems(items, SOURCES) == [
        "q001: cites Allianz terms but names no insurer",
        "q002: allianz-ac is outside the scope of PZU",
        "q003: unknown insurer Warta",
        "q003: allianz-ac is outside the scope of Warta",
    ]
