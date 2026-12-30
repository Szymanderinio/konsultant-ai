"""The sentences that the model points at: together they are the whole passage, word for word."""

import pytest

from konsultant_ai.answering.sentences import numbered, spans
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
        (  # letters, dashes and a comma before an item
            "Nie płacimy za szkody, gdy: a) kierowca uciekł z miejsca, "
            + "2a) auto brało udział w wyścigu, - szkoda powstała poza Polską.",
            [
                "Nie płacimy za szkody, gdy:",
                "a) kierowca uciekł z miejsca,",
                "2a) auto brało udział w wyścigu,",
                "- szkoda powstała poza Polską.",
            ],
        ),
        (  # a Polish capital, a quotation mark, a bracket and a paragraph sign start a sentence
            "Umowa trwa jeden rok. Świadczenia opisuje tabela niżej. „Pojazd” to samochód osobowy. "
            + "(Limit jest w tabeli.) § 5 ust. 1 stosuje się dalej.",
            [
                "Umowa trwa jeden rok.",
                "Świadczenia opisuje tabela niżej.",
                "„Pojazd” to samochód osobowy.",
                "(Limit jest w tabeli.) § 5 ust. 1 stosuje się dalej.",
            ],
        ),
        (  # three words are too few for a sentence
            "Nie płacimy za szkody w wyścigu; ani na torze; ani w czasie jazdy próbnej.",
            ["Nie płacimy za szkody w wyścigu;", "ani na torze; ani w czasie jazdy próbnej."],
        ),
        (  # a company and a year go on before a dash or a bracket
            "Dzwonisz do UNIQA TU S.A. - najpóźniej 6 godzin przed zwrotem. "
            + "Ustawa z 2003 r. (Dz. U. poz. 1152) też obowiązuje. "
            + "Płaci UNIQA TU S.A. Reszta jest w tabeli.",
            [
                "Dzwonisz do UNIQA TU S.A. - najpóźniej 6 godzin przed zwrotem.",
                "Ustawa z 2003 r. (Dz. U. poz. 1152) też obowiązuje.",
                "Płaci UNIQA TU S.A.",
                "Reszta jest w tabeli.",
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


@pytest.mark.parametrize(
    "form",
    [
        "art. 6",
        "ust. 2",
        "pkt. 3",
        "Dz. U",
        "ul. Gdańska 132",
        "rozdz. 32",
        "ppkt. 2",
        "Dz. Urz. UE",
        "T.U. S.A",
    ],
)
def test_a_short_form_before_a_number_or_a_capital_does_not_end_a_sentence(form: str) -> None:
    first = f"Ten obowiązek opisuje dalej {form}."
    assert cut(f"{first} Reszta jest w tabeli.") == [first, "Reszta jest w tabeli."]


def test_a_long_sentence_stays_whole() -> None:
    text = ", ".join(["kradzież z włamaniem do pojazdu"] * 30) + "."
    assert cut(f"{text} Reszta jest w tabeli.") == [text, "Reszta jest w tabeli."]


def items(*texts: str) -> Chunk:
    """A passage as `chunks_to_index` makes it: it knows where each item after the first starts."""
    starts = [len(" ".join(texts[:n])) + 1 for n in range(1, len(texts))]
    return Chunk("uniqa", " ".join(texts), "", ((0, 3),), 0, tuple(starts))


def test_the_end_of_one_item_and_the_start_of_the_next_are_never_one_sentence() -> None:
    limit = "holowanie do miejsca zamieszkania, jednak nie dalej niż 1200 km od miejsca zdarzenia,"
    people = "gdy laweta nie może zabrać osób, organizujemy transport kierowcy i pasażerów,"
    found = numbered([items(limit, people)])
    assert [sentence.text for sentence in found.values()] == [limit, people]


def test_an_item_of_a_few_words_goes_with_its_neighbour_and_both_stay_whole() -> None:
    found = numbered([items("samochody osobowe;", "motocykle o pojemności do 125 cm,", "quady")])
    assert [sentence.text for sentence in found.values()] == [
        "samochody osobowe; motocykle o pojemności do 125 cm,",
        "quady",
    ]


@pytest.mark.parametrize("starts", [(), (12, 48)])
def test_nothing_of_the_passage_is_lost_between_the_sentences(starts: tuple[int, ...]) -> None:
    text = "Masz 7 dni.\nPotem: 1) nic; 2) mniej, o ile\n- zgłosisz.  Koniec sprawy jest tutaj"
    assert "".join(text[start:end] for start, end in spans(text, starts)) == text


def test_the_numbers_go_on_through_all_the_passages() -> None:
    first = Chunk("oc", "Składka jest płatna z góry. Masz 7 dni na zgłoszenie.", "", ((0, 3),))
    second = Chunk("ac", "Pakiet obejmuje auto zastępcze.", "Max", ((0, 9),))
    assert [(n, s.passage.document, s.text) for n, s in numbered([first, second]).items()] == [
        (1, "oc", "Składka jest płatna z góry."),
        (2, "oc", "Masz 7 dni na zgłoszenie."),
        (3, "ac", "Pakiet obejmuje auto zastępcze."),
    ]
