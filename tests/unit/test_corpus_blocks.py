"""Headings and paragraphs come from Docling's JSON, without what repeats on every page."""

import json
from pathlib import Path

import pytest

from konsultant_ai.corpus.blocks import Block, blocks_of, load_blocks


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


def test_a_document_that_was_not_converted_says_how_to_get_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="run `make corpus`"):
        load_blocks(tmp_path, "pzu-auto")


@pytest.mark.parametrize("doc", [{}, {"texts": []}])
def test_a_document_without_text_is_refused(tmp_path: Path, doc: dict[str, object]) -> None:
    # An empty document would only lower the results, with nothing failing.
    (tmp_path / "pzu-auto.json").write_text(json.dumps(doc))

    with pytest.raises(ValueError, match="pzu-auto has no text"):
        load_blocks(tmp_path, "pzu-auto")
