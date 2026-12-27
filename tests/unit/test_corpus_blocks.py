"""Headings and paragraphs come from Docling's JSON, without what repeats on every page."""

import json
from pathlib import Path

import pytest

from konsultant_ai.corpus.blocks import Block, blocks_of, load_blocks
from konsultant_ai.corpus.sources import Source

PZU = Source(
    id="pzu-auto",
    scope="ac",
    publisher="PZU",
    title="OWU",
    url="https://example.com/owu.pdf",
    sha256="0" * 64,
    pages=28,
)


def item(text: str, label: str, layer: str = "body", page: int = 1) -> dict[str, object]:
    return {
        "text": text,
        "label": label,
        "content_layer": layer,
        "prov": [{"page_no": page}],
    }


def test_blocks_keep_the_order_and_know_the_headings() -> None:
    doc: dict[str, object] = {
        "texts": [
            item("Kradzież", "section_header"),
            item("Zgłoś ją policji.", "text"),
            item("dowód rejestracyjny", "list_item"),
        ]
    }

    assert blocks_of(doc) == [
        Block(text="Kradzież", is_heading=True),
        Block(text="Zgłoś ją policji.", is_heading=False),
        Block(text="dowód rejestracyjny", is_heading=False),
    ]


def test_page_headers_and_footers_are_left_out() -> None:
    # They sit between two halves of a sentence that goes over a page break.
    doc: dict[str, object] = {
        "texts": [
            item("Szkodę zgłoś w ciągu", "text"),
            item("strona 7 z 42", "page_footer", layer="furniture"),
            item("7 dni.", "text"),
        ]
    }

    assert [block.text for block in blocks_of(doc)] == ["Szkodę zgłoś w ciągu", "7 dni."]


def test_page_numbers_that_docling_took_for_text_are_left_out() -> None:
    # Both Allianz files: Docling labels the number as body text, on page 10 digit by digit.
    doc: dict[str, object] = {
        "texts": [
            item("Suma ubezpieczenia wynosi", "text", page=10),
            item("1", "text", page=10),
            item("0", "text", page=10),
            item("500", "text", page=10),
            item("zł.", "text", page=11),
        ]
    }

    assert [b.text for b in blocks_of(doc)] == ["Suma ubezpieczenia wynosi", "500", "zł."]


def at(page: int, left: int, right: int, top: int, bottom: int) -> list[dict[str, object]]:
    """A place on a page. Docling measures from the bottom of the page, so the top is larger."""
    return [{"page_no": page, "bbox": {"l": left, "r": right, "t": top, "b": bottom}}]


def placed(text: str, prov: list[dict[str, object]]) -> dict[str, object]:
    return {**item(text, "text"), "prov": prov}


def one_cell_table(text: str, prov: list[dict[str, object]]) -> dict[str, object]:
    cell = {"text": text, "column_header": False, "row_section": False, "start_col_offset_idx": 0}
    return {"data": {"grid": [[cell]]}, "prov": prov}


def test_a_table_comes_after_the_text_right_above_it_in_its_column() -> None:
    # PZU, page 10: the depreciation belongs to point a). Docling's own order puts it after
    # paragraph 5, where the same percentages would seem to apply to every part.
    doc: dict[str, object] = {
        "texts": [
            placed("a) części oryginalne, pomniejszone:", at(10, 43, 195, 345, 326)),
            placed("b) części porównywalnej jakości.", at(10, 43, 142, 247, 235)),
            placed("7. Bez rachunków", at(10, 214, 392, 555, 350)),
        ],
        "tables": [one_cell_table("do 3 lat: 30%", at(10, 24, 205, 322, 252))],
    }

    assert blocks_of(doc) == [
        Block(text="a) części oryginalne, pomniejszone:", is_heading=False),
        Block(text="do 3 lat: 30%", is_heading=False),
        Block(text="b) części porównywalnej jakości.", is_heading=False),
        Block(text="7. Bez rachunków", is_heading=False),
    ]


@pytest.mark.parametrize(
    ("page", "expected"),
    [
        (2, ["strona 1", "tabela", "strona 2"]),
        (3, ["strona 1", "strona 2", "tabela"]),
    ],
)
def test_a_table_with_no_text_above_it_opens_its_page(page: int, expected: list[str]) -> None:
    doc: dict[str, object] = {
        "texts": [
            placed("strona 1", at(1, 20, 200, 500, 400)),
            placed("strona 2", at(2, 20, 200, 300, 200)),
        ],
        "tables": [one_cell_table("tabela", at(page, 20, 200, 500, 400))],
    }

    assert [block.text for block in blocks_of(doc)] == expected


def test_two_tables_under_one_text_keep_their_order() -> None:
    doc: dict[str, object] = {
        "texts": [placed("Limity:", at(1, 20, 200, 500, 490))],
        "tables": [
            one_cell_table("pierwsza", at(1, 20, 200, 480, 400)),
            one_cell_table("druga", at(1, 20, 200, 390, 300)),
        ],
    }

    assert [block.text for block in blocks_of(doc)] == ["Limity:", "pierwsza", "druga"]


def test_a_table_on_a_skipped_page_is_left_out() -> None:
    doc: dict[str, object] = {
        "texts": [placed("Limity:", at(12, 20, 200, 500, 490))],
        "tables": [one_cell_table("Standard: 650 km", at(12, 20, 200, 480, 400))],
    }

    assert [b.text for b in blocks_of(doc, skipped_table_pages=(12, 13))] == ["Limity:"]


def test_a_document_that_was_not_converted_says_how_to_get_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="run `make corpus`"):
        load_blocks(tmp_path, PZU)


@pytest.mark.parametrize("doc", [{}, {"texts": []}])
def test_a_document_without_text_is_refused(tmp_path: Path, doc: dict[str, object]) -> None:
    # An empty document would only lower the results, with nothing failing.
    (tmp_path / "pzu-auto.json").write_text(json.dumps(doc))

    with pytest.raises(ValueError, match="pzu-auto has no text"):
        load_blocks(tmp_path, PZU)
