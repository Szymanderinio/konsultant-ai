"""The tables of the real documents, each under the sentence that announces it (decision 0012)."""

import re

import pytest

from konsultant_ai.answering.sentences import numbered
from konsultant_ai.corpus.blocks import load_blocks
from konsultant_ai.corpus.build import CONVERTED, SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.compare import load_benchmark
from konsultant_ai.retrieval.chunking import chunks_to_index
from konsultant_ai.retrieval.models import token_counter

pytestmark = pytest.mark.corpus


@pytest.mark.parametrize(
    ("document", "row", "above"),
    [
        ("pzu-auto", "Okres eksploatacji pojazdu: do 3 lat", "według poniższych wskaźników:"),
        ("generali-assistance", "Strefa podróży: Polska", "Szczegóły ubezpieczenia (tabela 1)"),
        ("allianz-ac", "Wariant ubezpieczenia: Autocasco Gotówka", "ubezpieczenia Autocasco:"),
        ("allianz-ac", "Okres Eksploatacji Pojazdu: 3 lata", "zgodnie z poniższą tabelą:"),
    ],
)
def test_a_table_is_under_the_sentence_that_announces_it(
    document: str, row: str, above: str
) -> None:
    source = next(s for s in load_sources(SOURCES) if s.id == document)
    texts = [block.text for block in load_blocks(CONVERTED, source)]

    places = [i for i, text in enumerate(texts) if text.startswith(row)]

    assert places
    assert all(texts[i - 1].endswith(above) for i in places)


def test_no_limit_of_the_plus_variant_is_called_standard() -> None:
    # Allianz moved the names of the variants by one column: the 650 km tow is in § 12, "Plus".
    # Read the way `make compare` reads the documents.
    texts = [block.text for block in load_benchmark().documents["allianz-assistance"]]

    assert texts
    assert not [text for text in texts if "STANDARD:" in text]


def test_tables_of_paragraph_numbers_are_left_out() -> None:
    texts = [b.text for blocks in load_benchmark().documents.values() for b in blocks]

    assert not [text for text in texts if re.match(r"rodzaj informacji:", text, re.IGNORECASE)]


def test_every_disputed_sentence_is_on_the_pages_that_the_source_list_names() -> None:
    # A new version of the terms can move or repair them, and the assistant would go on refusing.
    benchmark = load_benchmark()
    chunks = chunks_to_index(benchmark.documents, token_counter())
    marks = [
        (source.id, words, page)
        for source in benchmark.sources
        for mark in source.disputed
        for words in mark.words
        for page in mark.pages
    ]
    found = {
        (sentence.passage.document, words, sentence.passage.page_at(sentence.start))
        for sentence in numbered(chunks).values()
        for _, words, _ in marks
        if words in " ".join(sentence.text.split())
    }

    assert marks
    assert not [mark for mark in marks if mark not in found]
