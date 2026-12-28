"""The marks and the summary of `make compare-answers`, on answers written by hand."""

from pathlib import Path

import pytest

from konsultant_ai.answering.reply import Citation
from konsultant_ai.evaluation.compare_answers import (
    Outcome,
    Question,
    Record,
    is_right,
    kind_of,
    known_records,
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
) -> Record:
    cited = [Citation(document, "", 3, quote)] if outcome == "answered" else []
    return Record(
        id="q001",
        request="r",
        outcome=outcome,
        citations=cited,
        answer="Masz siedem dni.",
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
    ("question", "given", "right"),
    [
        (FOUND, record(), True),
        (FOUND, record(quote="na zgłoszenie szkody od dnia zdarzenia."), True),  # a part of it
        (FOUND, record(quote="Składka jest płatna z góry."), False),  # true, but another sentence
        (FOUND, record(document="ac"), False),
        (FOUND, record("not_in_terms"), False),
        (FOUND, record("false_quote"), False),
        (NOT_THERE, record("not_in_terms"), True),
        (NOT_THERE, record("false_quote"), False),
        (NOT_THERE, record(), False),
    ],
)
def test_right_is_the_right_quote_or_the_admission(
    question: Question, given: Record, right: bool
) -> None:
    assert is_right(question, given) is right


def test_the_row_counts_each_kind_of_question_apart() -> None:
    questions = [FOUND, NOT_THERE, MISSED]
    records = [record(whole_s=2.0), record("not_in_terms", checked_s=None), record("false_quote")]
    assert table_row("haiku", questions, records) == (
        "| haiku | 1 of 1 | 1 of 1 | 1 of 3 | 1.0, 1.0 | 2.0, 2.0 | 1.00 |"
    )


def test_a_step_leaves_out_the_questions_whose_answer_the_search_did_not_find() -> None:
    questions = [FOUND, NOT_THERE, MISSED]
    simpler = [record("not_in_terms"), record("not_in_terms"), record("false_quote")]
    other = [record(), record(), record()]
    assert step_line("a", questions, simpler, other) == "- a: 1 gained, 1 lost, p = 1.000"


def test_a_paid_answer_is_used_again_only_for_the_same_request(tmp_path: Path) -> None:
    file = tmp_path / "run.jsonl"
    file.write_text(record().model_dump_json() + "\n", encoding="utf-8")
    assert list(known_records(file)) == ["r"]
    assert known_records(tmp_path / "none.jsonl") == {}
