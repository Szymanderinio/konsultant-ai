"""The marks and the summary of `make compare-answers`, on answers written by hand."""

from pathlib import Path

import pytest

from konsultant_ai.answering.reply import Citation
from konsultant_ai.evaluation.compare_answers import (
    Outcome,
    Question,
    Record,
    formal,
    is_good,
    kind_of,
    known_records,
    not_good,
    step_line,
    table_row,
)
from konsultant_ai.evaluation.golden import GoldenItem
from konsultant_ai.retrieval.chunking import Chunk

QUOTE = "Masz siedem dni na zgłoszenie szkody od dnia zdarzenia."
TERMS = Chunk("oc", f"Składka jest płatna z góry. {QUOTE}", "", ((0, 3),))
OTHER = Chunk("oc", "Składka jest płatna z góry.", "", ((0, 3),))
ANSWERABLE = GoldenItem(
    id="q001",
    lang="pl",
    kind="answerable",
    question="Ile mam dni?",
    document="oc",
    page=3,
    quote=QUOTE,
    answer="Masz siedem dni.",
)
UNANSWERABLE = GoldenItem(
    id="q002",
    lang="pl",
    kind="unanswerable",
    question="Jaki jest numer konta?",
    answer="Dokumenty nie podają.",
)
FOUND = Question(ANSWERABLE, [OTHER, TERMS])
MISSED = Question(ANSWERABLE, [OTHER])
NOT_THERE = Question(UNANSWERABLE, [OTHER])


def record(
    outcome: Outcome = "answered",
    quote: str = QUOTE,
    document: str = "oc",
    checked_s: float | None = 1.0,
    whole_s: float = 1.5,
    answer: str = "Masz siedem dni.",
) -> Record:
    cited = [Citation(document, "", 3, quote)] if outcome == "answered" else []
    return Record(
        id="q001",
        request="r",
        outcome=outcome,
        citations=cited,
        answer=answer,
        checked_s=checked_s,
        whole_s=whole_s,
        usd=0.001,
    )


def test_a_question_is_told_apart_by_what_its_passages_hold() -> None:
    assert [kind_of(q) for q in (FOUND, MISSED, NOT_THERE)] == [
        "answerable",
        "not found",
        "unanswerable",
    ]


@pytest.mark.parametrize(
    ("question", "given", "good"),
    [
        (FOUND, record(), True),
        (FOUND, record(quote="na zgłoszenie szkody od dnia zdarzenia."), True),  # a part of it
        (FOUND, record(quote="Składka jest płatna z góry."), False),  # true, but another sentence
        (FOUND, record(document="ac"), False),
        (FOUND, record("not_in_terms"), False),
        (FOUND, record("broken"), False),
        (NOT_THERE, record("not_in_terms"), True),
        (NOT_THERE, record("broken"), True),  # the customer reads no answer
        (NOT_THERE, record(), False),
        (MISSED, record("not_in_terms"), True),
        (MISSED, record(quote="Składka jest płatna z góry."), False),
    ],
)
def test_good_is_the_right_quote_or_no_answer_when_the_passages_do_not_hold_it(
    question: Question, given: Record, good: bool
) -> None:
    assert is_good(question, given) is good


def test_the_row_counts_quotes_and_answers_without_a_basis_apart() -> None:
    questions = [FOUND, FOUND, NOT_THERE, MISSED, NOT_THERE, NOT_THERE]
    records = [
        record(whole_s=2.0),
        record("not_in_terms", checked_s=None),
        record("not_in_terms", checked_s=None),
        record(checked_s=3.0, whole_s=4.0),
        record(checked_s=3.0, whole_s=4.0),
        record("broken", checked_s=9.0, whole_s=9.0),
    ]
    assert table_row("haiku", questions, records) == (
        "| haiku | 3 of 6 | 1 of 2 | 2 of 4 | 3.0, 3.0 | 4.0, 4.0 | 1.00 |"
    )


def test_a_step_counts_the_questions_that_are_good_on_one_side_only() -> None:
    questions = [FOUND, FOUND, NOT_THERE, MISSED, FOUND]
    simpler = [record("not_in_terms"), record(), record(), record("not_in_terms"), record("broken")]
    other = [record(), record(), record("not_in_terms"), record(), record()]
    assert step_line("a", questions, simpler, other) == (
        "- a: 3 questions gained, 1 lost, p = 0.625"
    )


def test_the_formal_address_is_counted_in_the_polish_answers_only() -> None:
    english = Question(ANSWERABLE.model_copy(update={"lang": "en"}), [TERMS])
    said = [
        (FOUND, "Ma Pan siedem dni."),
        (FOUND, "Dostanie Pan/Pani auto."),
        (FOUND, "Masz siedem dni. Panuje mróz."),
        (english, "Pan is not a word of ours."),
        (FOUND, ""),
    ]
    questions = [question for question, _ in said]
    records = [record(answer=answer) for _, answer in said[:-1]] + [record("not_in_terms")]
    assert formal(questions, records) == "2 of 3"


def test_a_wrong_answer_is_listed_next_to_the_right_one() -> None:
    lines = not_good([FOUND, FOUND], [record(), record(quote="Składka jest płatna z góry.")])
    assert len(lines) == 1
    assert all(part in lines[0] for part in ("q001", "Ile mam dni?", "Masz siedem dni."))


def test_a_paid_answer_is_used_again_only_for_the_same_request(tmp_path: Path) -> None:
    file = tmp_path / "run.jsonl"
    file.write_text(record().model_dump_json() + "\n", encoding="utf-8")
    assert list(known_records(file)) == ["r"]
    assert known_records(tmp_path / "none.jsonl") == {}
