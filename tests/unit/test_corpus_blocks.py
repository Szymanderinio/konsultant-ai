"""Headings and paragraphs come from Docling's JSON, without what repeats on every page."""

from konsultant_ai.corpus.blocks import Block, blocks_of


def item(text: str, label: str, layer: str = "body") -> dict[str, object]:
    return {"text": text, "label": label, "content_layer": layer}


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
