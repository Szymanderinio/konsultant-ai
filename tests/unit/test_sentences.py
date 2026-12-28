"""The sentences that the model points at: together they are the whole passage, word for word."""

import pytest

from konsultant_ai.answering.sentences import LONGEST, numbered, spans
from konsultant_ai.retrieval.chunking import Chunk


def cut(text: str) -> list[str]:
    return [text[start:end].strip() for start, end in spans(text)]


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        (
            "Masz 7 dni na zgłoszenie szkody. Potem możemy zmniejszyć odszkodowanie.",
            ["Masz 7 dni na zgłoszenie szkody.", "Potem możemy zmniejszyć odszkodowanie."],
        ),
        (  # short forms do not end a sentence
            "Zgodnie z art. 16 ust. 1 pkt. 2 ustawy masz obowiązek. Reszta jest w tabeli.",
            [
                "Zgodnie z art. 16 ust. 1 pkt. 2 ustawy masz obowiązek.",
                "Reszta jest w tabeli.",
            ],
        ),
        (
            "Zdarzenie losowe to np. Powódź albo pożar w poz. Dom. Reszta jest w tabeli.",
            ["Zdarzenie losowe to np. Powódź albo pożar w poz. Dom.", "Reszta jest w tabeli."],
        ),
        (  # each item of a list apart
            "Nie odpowiadamy za szkody: 1) powstałe wskutek zassania wody; 2) powstałe na torze.",
            [
                "Nie odpowiadamy za szkody:",
                "1) powstałe wskutek zassania wody;",
                "2) powstałe na torze.",
            ],
        ),
        (  # a heading of two words is no sentence of its own
            "§ 8. Zgłoszenie szkody następuje przez telefon.",
            ["§ 8. Zgłoszenie szkody następuje przez telefon."],
        ),
    ],
)
def test_a_passage_is_cut_into_sentences_and_items(text: str, sentences: list[str]) -> None:
    assert cut(text) == sentences


@pytest.mark.parametrize("form", ["art. 6", "ust. 2", "pkt. 3", "Dz. U"])
def test_a_short_form_before_a_number_or_a_capital_does_not_end_a_sentence(form: str) -> None:
    first = f"Ten obowiązek opisuje dalej {form}."
    assert cut(f"{first} Reszta jest w tabeli.") == [first, "Reszta jest w tabeli."]


def test_a_very_long_sentence_is_cut_at_its_commas() -> None:
    text = ", ".join(["kradzież z włamaniem do pojazdu"] * 30) + "."
    parts = cut(text)
    assert len(parts) > 1
    assert max(len(part.split()) for part in parts) <= LONGEST


def test_nothing_of_the_passage_is_lost_between_the_sentences() -> None:
    text = "Masz 7 dni.\nPotem: 1) nic; 2) mniej, o ile\n- zgłosisz.  Koniec sprawy jest tutaj"
    assert "".join(text[start:end] for start, end in spans(text)) == text


def test_the_numbers_go_on_through_all_the_passages() -> None:
    first = Chunk("oc", "Składka jest płatna z góry. Masz 7 dni na zgłoszenie.", "", ((0, 3),))
    second = Chunk("ac", "Pakiet obejmuje auto zastępcze.", "Max", ((0, 9),))
    assert [(n, s.passage.document, s.text) for n, s in numbered([first, second]).items()] == [
        (1, "oc", "Składka jest płatna z góry."),
        (2, "oc", "Masz 7 dni na zgłoszenie."),
        (3, "ac", "Pakiet obejmuje auto zastępcze."),
    ]
