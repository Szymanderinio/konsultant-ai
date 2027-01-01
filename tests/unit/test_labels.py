"""The draw of the answers to label: which ones a person gets, and that the exam stays unseen."""

import asyncio
from collections import Counter

import pytest

from konsultant_ai.answering.reply import Citation
from konsultant_ai.evaluation import labels as module
from konsultant_ai.evaluation.compare_answers import LOCAL, Outcome, Question, Record
from konsultant_ai.evaluation.golden import GoldenItem
from konsultant_ai.evaluation.labels import (
    LABELS,
    TO_LABEL,
    draw,
    load_labels,
    load_to_label,
)


def pair(number: int, outcome: Outcome = "answered") -> tuple[Question, Record]:
    item = GoldenItem(
        id=f"q{number:03}",
        lang="pl",
        kind="unanswerable",
        question=f"Pytanie {number}?",
        answer="Dokumenty nie podają.",
    )
    record = Record(
        id=item.id,
        request="r",
        outcome=outcome,
        citations=[Citation("oc", "WARIANT EXTRA", 3, f"Cytat {number}.")],
        answer=f"Odpowiedź {number}.",
        checked_s=1.0,
        whole_s=2.0,
        usd=0.0,
    )
    return Question(item, []), record


GIVEN = {"small": [pair(n) for n in range(1, 11)], "large": [pair(n) for n in range(1, 31)]}
SHARES = {"small": (2, 4), "large": (1, 3)}


def test_each_part_has_its_share_of_every_model_and_the_tuning_comes_first() -> None:
    drawn = draw(GIVEN, SHARES, seed=1)

    parts = [(one.part, one.model) for one in drawn]
    assert {key: parts.count(key) for key in parts} == {
        ("tuning", "small"): 2,
        ("tuning", "large"): 1,
        ("exam", "small"): 4,
        ("exam", "large"): 3,
    }
    assert [one.part for one in drawn] == ["tuning"] * 3 + ["exam"] * 7
    assert [one.id for one in drawn] == [f"a{number:02}" for number in range(1, 11)]


@pytest.mark.parametrize("seed", range(20))
def test_a_question_is_drawn_once_whichever_model_answered_it(seed: int) -> None:
    drawn = draw(GIVEN, SHARES, seed)

    assert len({one.question_id for one in drawn}) == len(drawn)


def test_an_answer_comes_with_its_own_quote_and_the_variant_above_it() -> None:
    drawn = draw(GIVEN, SHARES, seed=1)
    assert len(drawn) == 10
    for one in drawn:
        number = int(one.question_id[1:])
        quote = Citation("oc", "WARIANT EXTRA", 3, f"Cytat {number}.")
        said = (one.question, one.citations, one.answer)
        assert said == (f"Pytanie {number}?", [quote], f"Odpowiedź {number}.")


def test_the_same_seed_draws_the_same_answers_and_another_one_does_not() -> None:
    assert draw(GIVEN, SHARES, seed=1) == draw(GIVEN, SHARES, seed=1)
    assert draw(GIVEN, SHARES, seed=1) != draw(GIVEN, SHARES, seed=2)


def test_only_what_a_customer_read_as_an_answer_is_drawn() -> None:
    refused = [pair(n, "not_in_terms") for n in range(1, 6)]
    given = {"small": [*refused, *(pair(n) for n in range(6, 9))]}

    drawn = draw(given, {"small": (1, 2)}, seed=1)

    assert {one.question_id for one in drawn} == {"q006", "q007", "q008"}


def test_too_few_answers_stop_the_draw() -> None:
    with pytest.raises(ValueError, match="small: 10 answers, 11 needed"):
        _ = draw(GIVEN, {"small": (5, 6)}, seed=1)


def test_the_labels_say_which_answers_of_the_exam_the_owner_read() -> None:
    parts = {one.id: one.part for one in load_to_label(TO_LABEL)}
    labels = load_labels(LABELS)

    assert len({label.id for label in labels}) == len(labels)
    assert {label.id for label in labels if parts[label.id] == "tuning"} == {
        f"a{number:02}" for number in range(1, 16)
    }
    assert Counter(label.by for label in labels if parts[label.id] == "exam") == {
        "the owner, who saw the marks of ten Claude agents": 8,
        "most of ten Claude agents, approved by the owner": 22,
    }


def test_a_bad_answer_has_a_reason() -> None:
    assert [label.id for label in load_labels(LABELS) if not label.good and not label.why] == []


def test_the_answers_are_not_drawn_again_under_the_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    async def paid() -> None:
        raise AssertionError("asked the models")

    monkeypatch.setattr(module, "load_questions", paid)
    before = TO_LABEL.read_bytes()
    with pytest.raises(SystemExit, match=r"labels\.jsonl"):
        asyncio.run(module.main())
    assert TO_LABEL.read_bytes() == before


def test_the_shares_are_the_ones_agreed_with_the_owner() -> None:
    assert sorted(module.SHARES.values()) == [(3, 6), (3, 6), (9, 18)]
    assert module.SHARES[LOCAL] == (9, 18)
