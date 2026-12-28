"""The tables of the real documents, each under the sentence that announces it (decision 0012)."""

import re

import pytest

from konsultant_ai.corpus.blocks import load_blocks
from konsultant_ai.corpus.build import CONVERTED, SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.compare import load_benchmark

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
