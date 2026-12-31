"""The counting of the experiment with speech (decision 0029), before any recording is measured."""

import re

import pytest

from experiments.speech import HINT, SENTENCES, Sentence, distance, heard, words
from konsultant_ai.evaluation.compare_guards import load


def sentence(number: str, text: str = "") -> Sentence:
    return Sentence(id="s", kind="k", number=number, text=text)


@pytest.mark.parametrize(
    ("number", "transcript"),
    [
        ("PL860319", "Chciałbym opłacić 2. ratę, polisa PL-860319."),
        ("PL417205", "Numer polisy PL 417 205, stłuczka"),
        ("PL417205", "Numer polisy PEEL 417205, stłuczka"),
        ("WA7Z41B", "Auto ma rejestrację WA7Z 41B i stoi"),
        ("WA7Z41B", "rejestrację wu a 7 zet 41 be, nie odpala"),
        ("SZ20418", "Szkoda SZ-20418"),
    ],
)
def test_a_number_is_whole_however_it_is_written(number: str, transcript: str) -> None:
    one = heard(sentence(number), transcript)

    assert (one.whole, one.wrong_digits) == (True, 0)


@pytest.mark.parametrize(
    ("number", "transcript", "wrong"),
    [
        ("WA7Z41B", "rejestrację SWA 7Z41B", 0),  # a letter too many
        ("WA7Z41B", "rejestrację WA 7Z41BD", 0),
        ("WA7Z41B", "rejestrację WA 7S41B", 0),
        ("PL417205", "polisy 417205", 0),  # the letters are lost
        ("PL417205", "polisy PL-417215", 1),
        ("41251703845", "PESEL to 412517038455", 1),
        ("41251703845", "PESEL to 4125170384", 1),
        ("41251703845", "PESEL to 412 517 038 45 6", 1),
        ("41251703845", "PESEL to 412, 517, 038, 45, 6", 1),
        ("52310962712", "PESEL to 5 52310962712", 1),
        ("52310962712", "PESEL to 5, 52310962712", 1),
        ("PL860319", "opłacić 2. ratę, polisa PL-860318", 2),  # the other digits count then
        ("41251703845", "PESEL to czterdzieści jeden", 11),
    ],
)
def test_a_changed_number_is_not_whole(number: str, transcript: str, wrong: int) -> None:
    one = heard(sentence(number), transcript)

    assert (one.whole, one.wrong_digits) == (False, wrong)


def test_the_distance_counts_replaced_lost_and_added_digits() -> None:
    assert [distance("1234", other) for other in ("1234", "1294", "124", "12534", "")] == [
        0, 1, 1, 1, 4,
    ]  # fmt: skip


@pytest.mark.parametrize("number", ["PL-417205", "PEEL 417205", "PL 417215"])
def test_the_number_is_no_part_of_the_words(number: str) -> None:
    said = words(f"Numer polisy {number}, stłuczka była dzisiaj.", "PL417205")

    assert said == "numer polisy stłuczka była dzisiaj"


def test_a_changed_word_stays_in_the_words() -> None:
    assert words("Auto stoi na poboczu", "WA7Z41B") != words("Auto stoi na boku", "WA7Z41B")


def test_every_sentence_has_its_number_whole_and_the_hint_has_none() -> None:
    sentences = load(Sentence, SENTENCES)

    assert len(sentences) == 10
    assert all(heard(one, one.text).whole for one in sentences)
    assert not any(heard(one, HINT).whole for one in sentences)
    assert not {re.sub(r"\D", "", one.number) for one in sentences} & set(re.findall(r"\d+", HINT))
