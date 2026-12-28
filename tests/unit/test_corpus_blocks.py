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


def at(page: int, left: int, right: int, top: int, bottom: int) -> list[dict[str, object]]:
    """A place on a page. Docling measures from the bottom of the page, so the top is larger."""
    return [{"page_no": page, "bbox": {"l": left, "r": right, "t": top, "b": bottom}}]


def item(text: str, label: str, layer: str = "body", page: int = 1) -> dict[str, object]:
    return {
        "text": text,
        "label": label,
        "content_layer": layer,
        "prov": at(page, 0, 0, 0, 0),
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
        Block(text="Kradzież", is_heading=True, page=1),
        Block(text="Zgłoś ją policji.", is_heading=False, page=1),
        Block(text="dowód rejestracyjny", is_heading=False, page=1),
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


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("od\xadszko\xaddowania.", "odszkodowania."),
        ("odpo\xad wiednie", "odpowiednie"),
        ("Euro\xad-", "Euro-"),
        ("3) \x07szkoda całkowita", "3) szkoda całkowita"),
    ],
)
def test_invisible_characters_do_not_cut_words(raw: str, clean: str) -> None:
    # PZU: a soft hyphen in 14 words, which a search by words would not find, and a bell character
    # in most list items.
    assert blocks_of({"texts": [item(raw, "text")]}) == [
        Block(text=clean, is_heading=False, page=1)
    ]


def placed(text: str, prov: list[dict[str, object]]) -> dict[str, object]:
    return {**item(text, "text"), "prov": prov}


def test_a_chapter_number_comes_before_its_chapter() -> None:
    # Generali, page 16: Docling reads the centred "Rozdział 28" first, so its rules seemed to be
    # those of chapter 27.
    doc: dict[str, object] = {
        "texts": [
            placed("Rozdział 28", at(16, 243, 292, 618, 608)),
            placed("Zasady zgłaszania szkód", at(16, 32, 503, 595, 480)),
            placed("Rozdział 27", at(16, 243, 292, 748, 738)),
            placed("Wysokość odszkodowania", at(16, 32, 503, 725, 640)),
        ]
    }

    assert [block.text for block in blocks_of(doc)] == [
        "Rozdział 27",
        "Wysokość odszkodowania",
        "Rozdział 28",
        "Zasady zgłaszania szkód",
    ]


@pytest.mark.parametrize(
    ("text", "is_heading"),
    [("§ 32", True), ("§32", True), ("Rozdział 26", True), ("§ 32 ust. 1", False), ("32", False)],
)
def test_a_line_with_only_a_chapter_number_is_a_heading(text: str, *, is_heading: bool) -> None:
    # Docling calls 30 of them plain text in the PZU terms and 2 in the Generali ones.
    assert blocks_of({"texts": [item(text, "text")]}) == [
        Block(text=text, is_heading=is_heading, page=1)
    ]


def test_the_line_after_a_part_number_is_its_title() -> None:
    # PZU: the names of two of its ten parts are plain text for Docling.
    doc: dict[str, object] = {
        "texts": [
            item("ROZDZIAŁ III", "section_header"),
            item("UBEZPIECZENIE PZU AUTO OCHRONA", "text"),
            item("Zakresem PAO objęte są szkody.", "text"),
        ]
    }

    assert [block.is_heading for block in blocks_of(doc)] == [True, True, False]


def test_a_centred_number_goes_over_the_short_title_beside_it() -> None:
    # Generali, page 6: neither the title nor the first point reaches the middle of the page, so
    # "Rozdział 3" landed inside its own chapter.
    doc: dict[str, object] = {
        "texts": [
            placed("Zawarcie umowy", at(6, 32, 170, 725, 715)),
            placed("1. Umowę zawrzesz:", at(6, 32, 160, 700, 690)),
            placed("w obecności naszego przedstawiciela", at(6, 32, 503, 680, 660)),
            placed("Rozdział 3", at(6, 243, 292, 748, 738)),
        ]
    }

    assert [block.text for block in blocks_of(doc)][:2] == ["Rozdział 3", "Zawarcie umowy"]


def test_a_text_moved_up_its_column_does_not_pass_the_other_one() -> None:
    doc: dict[str, object] = {
        "texts": [
            placed("lewa, dół", at(1, 20, 200, 100, 50)),
            placed("prawa, dół", at(1, 210, 390, 300, 200)),
            placed("prawa, góra", at(1, 210, 390, 700, 600)),
        ]
    }

    assert [b.text for b in blocks_of(doc)] == ["lewa, dół", "prawa, góra", "prawa, dół"]


def test_the_second_column_and_the_next_page_stay_where_they_are() -> None:
    doc: dict[str, object] = {
        "texts": [
            placed("lewa, dół", at(1, 20, 200, 100, 50)),
            placed("prawa, góra", at(1, 210, 390, 700, 600)),
            placed("następna strona", at(2, 20, 200, 700, 600)),
            placed("ten sam wiersz", at(2, 190, 390, 700, 600)),
        ]
    }

    assert [block.text for block in blocks_of(doc)] == [
        "lewa, dół", "prawa, góra", "następna strona", "ten sam wiersz",
    ]  # fmt: skip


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
        Block(text="a) części oryginalne, pomniejszone:", is_heading=False, page=10),
        Block(text="do 3 lat: 30%", is_heading=False, page=10),
        Block(text="b) części porównywalnej jakości.", is_heading=False, page=10),
        Block(text="7. Bez rachunków", is_heading=False, page=10),
    ]


def test_a_table_is_placed_by_the_nearest_text_above_it_on_its_page() -> None:
    doc: dict[str, object] = {
        "texts": [
            placed("inna strona", at(1, 20, 200, 520, 500)),
            placed("wyżej", at(2, 20, 200, 700, 690)),
            placed("zapowiedź:", at(2, 20, 200, 600, 499)),  # its box ends inside the table
            placed("uwaga w tabeli", at(2, 20, 200, 480, 470)),
            placed("niżej", at(2, 20, 200, 300, 290)),
        ],
        "tables": [one_cell_table("tabela", at(2, 20, 200, 500, 400))],
    }

    assert [block.text for block in blocks_of(doc)] == [
        "inna strona", "wyżej", "zapowiedź:", "tabela", "uwaga w tabeli", "niżej",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("column", "bottoms", "expected"),
    [
        ((20, 200), (600, 505), ["lewa", "tabela", "prawa"]),
        ((210, 390), (505, 600), ["lewa", "prawa", "tabela"]),
    ],
)
def test_a_text_in_the_other_column_is_not_above_the_table(
    column: tuple[int, int], bottoms: tuple[int, int], expected: list[str]
) -> None:
    # The other column has the lower text each time, so the height alone would choose it.
    doc: dict[str, object] = {
        "texts": [
            placed("lewa", at(1, 20, 200, 700, bottoms[0])),
            placed("prawa", at(1, 210, 390, 700, bottoms[1])),
        ],
        "tables": [one_cell_table("tabela", at(1, *column, 500, 400))],
    }

    assert [block.text for block in blocks_of(doc)] == expected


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


def test_a_text_and_a_table_row_know_their_page() -> None:
    doc: dict[str, object] = {
        "texts": [
            placed("Limity:", at(4, 20, 200, 500, 490)),
            placed("Koniec.", at(6, 20, 200, 700, 690)),
        ],
        "tables": [one_cell_table("Standard: 650 km", at(5, 20, 200, 480, 400))],
    }

    assert [(block.text, block.page) for block in blocks_of(doc)] == [
        ("Limity:", 4), ("Standard: 650 km", 5), ("Koniec.", 6),
    ]  # fmt: skip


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


def test_the_skipped_pages_of_a_source_reach_its_blocks(tmp_path: Path) -> None:
    doc = {
        "texts": [placed("Limity:", at(12, 20, 200, 500, 490))],
        "tables": [one_cell_table("Standard: 650 km", at(12, 20, 200, 480, 400))],
    }
    (tmp_path / "pzu-auto.json").write_text(json.dumps(doc))

    blocks = load_blocks(tmp_path, PZU.model_copy(update={"skipped_table_pages": (12,)}))

    assert [block.text for block in blocks] == ["Limity:"]


def test_a_document_that_was_not_converted_says_how_to_get_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="run `make corpus`"):
        load_blocks(tmp_path, PZU)


@pytest.mark.parametrize("doc", [{}, {"texts": []}])
def test_a_document_without_text_is_refused(tmp_path: Path, doc: dict[str, object]) -> None:
    # An empty document would only lower the results, with nothing failing.
    (tmp_path / "pzu-auto.json").write_text(json.dumps(doc))

    with pytest.raises(ValueError, match="pzu-auto has no text"):
        load_blocks(tmp_path, PZU)
