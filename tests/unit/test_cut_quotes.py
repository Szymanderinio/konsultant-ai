"""A count that says 0 has to see a quote that is cut (docs/measurements.md)."""

import pytest

from experiments.cut_quotes import is_cut, to_read

THEFT = ["po kradzieży zgłoś się do nas nie później niż", "w najbliższym dniu roboczym;"]
LIST = ["Holujemy pojazd:", "po awarii, do 150 km,", "po kradzieży, do 500 km albo", "po pożarze."]
TABLE = ["Pakiet: Max | Limit: 500 km", "parking | Limit: 3 dni", "nocleg | Limit: 3 doby"]
ADDRESS = ["Skargi: UNIQA TU S.A., 90-520 Łódź, ul. Gdańska 132. Odpowiadamy w 30 dni."]


@pytest.mark.parametrize(
    ("blocks", "quote", "cut"),
    [
        (THEFT, THEFT[0], True),  # the sentence goes on over the page
        (THEFT, THEFT[1], True),
        (THEFT, " ".join(THEFT), False),
        (ADDRESS, "Skargi: UNIQA TU S.A., 90-520 Łódź, ul.", True),
        (ADDRESS, "Gdańska 132. Odpowiadamy w 30 dni.", True),
        (ADDRESS, "Odpowiadamy w 30 dni.", False),
        (LIST, "po awarii, do 150 km,", False),
        (LIST, "po kradzieży, do 500 km albo", False),
        (LIST, "po awarii, do 150 km, po kradzieży,", True),
        (TABLE, "parking | Limit: 3 dni", False),
        ([*THEFT, "Wariant Plus:", "w najbliższym dniu roboczym;"], THEFT[1], False),  # once whole
    ],
)
def test_a_quote_is_cut_where_the_text_beside_it_goes_on(
    blocks: list[str], quote: str, cut: bool
) -> None:
    assert is_cut(quote, blocks) is cut


CENTRE = ["Zadzwoń do Centrum", "Alarmowym UNIQA. Czekamy całą dobę."]


@pytest.mark.parametrize(
    ("blocks", "quote", "unsure"),
    [
        (CENTRE, "Alarmowym UNIQA.", True),  # a capital letter hides that the sentence goes on
        (CENTRE, "Zadzwoń do Centrum", True),
        (CENTRE, "Czekamy całą dobę.", False),
        (LIST, "po awarii, do 150 km,", False),
        (LIST, "po kradzieży, do 500 km albo", False),
        (TABLE, "parking | Limit: 3 dni", False),
        (CENTRE, "text that is not there", True),
    ],
)
def test_a_quote_without_an_end_mark_beside_it_is_for_a_person_to_read(
    blocks: list[str], quote: str, unsure: bool
) -> None:
    assert to_read(quote, blocks) is unsure
