"""The gate in CI: the same questions and passages every time, and what makes a reply good."""

from collections.abc import AsyncGenerator, Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from konsultant_ai.answering.gateway import AnswerModel
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Citation
from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation import compare_answers as comparison
from konsultant_ai.evaluation import gate
from konsultant_ai.evaluation.compare_answers import Question, Record
from konsultant_ai.evaluation.gate import (
    DRAWN,
    GATE,
    MissingPassageError,
    Row,
    draw,
    hash_of,
    is_passed,
    load_rows,
    loose_numbers,
    refused,
    replies,
    with_passages,
)
from konsultant_ai.evaluation.golden import GOLDEN, GoldenItem, load_golden
from konsultant_ai.retrieval.chunking import Chunk

TERM = "Zgłoś szkodę w ciągu 7 dni od dnia zdarzenia, a kradzież auta w ciągu 24 godzin."
CHUNK = Chunk("pzu-auto", TERM, pages=((0, 3),))
OTHER = Chunk("pzu-auto", "Franszyza integralna wynosi 500 zł na każdą szkodę.", pages=((0, 9),))


def question(number: int, passage: Chunk = CHUNK, *, answered: bool = True) -> Question:
    item = GoldenItem(
        id=f"q{number:03}",
        lang="pl",
        kind="answerable" if answered else "unanswerable",
        question=f"Pytanie {number}: do kiedy zgłosić szkodę?",
        document="pzu-auto" if answered else None,
        page=3 if answered else None,
        quote=TERM if answered else None,
        answer="W ciągu 7 dni od zdarzenia.",
        insurer="PZU" if answered else None,
    )
    return Question(item, [passage])


def record(answer: str, quote: str = TERM) -> Record:
    citation = Citation("pzu-auto", "", 3, quote)
    return Record(
        id="q001", request="gate", outcome="answered", citations=[citation], answer=answer,
        checked_s=1.0, whole_s=1.0, usd=0.0,
    )  # fmt: skip


def test_the_gate_asks_20_questions_of_the_three_kinds_with_five_passages_each() -> None:
    rows, items = load_rows(GATE), {item.id: item for item in load_golden(GOLDEN)}
    kinds = [items[row.id].kind for row in rows]
    assert len({row.id for row in rows}) == sum(DRAWN.values()) == 20
    assert kinds.count("unanswerable") == DRAWN["unanswerable"]
    assert {len(row.passages) for row in rows} == {5}


def test_the_draw_takes_each_kind_and_is_the_same_every_time() -> None:
    held = [question(number) for number in range(1, 31)]
    missed = [question(number, OTHER) for number in range(31, 41)]
    unanswered = [question(number, answered=False) for number in range(41, 51)]
    rows = draw([*held, *missed, *unanswered])
    assert rows == draw([*held, *missed, *unanswered])
    numbers = [int(row.id[1:]) for row in rows]
    of_kind = [range(1, 31), range(31, 41), range(41, 51)]
    assert [sum(n in some for n in numbers) for some in of_kind] == [14, 2, 4]


def test_a_passage_is_found_by_its_hash_whatever_the_order_of_the_chunks() -> None:
    one, two = question(1), question(2, OTHER)
    rows = [gate.Row(id=q.item.id, passages=[hash_of(q.passages[0])]) for q in (one, two)]
    assert with_passages(rows, [two.item, one.item], [OTHER, CHUNK]) == [one, two]


def test_a_passage_that_is_cut_in_another_way_stops_the_gate() -> None:
    row = gate.Row(id="q001", passages=[hash_of(CHUNK)])
    shorter = Chunk("pzu-auto", TERM[:40], pages=((0, 3),))
    with pytest.raises(MissingPassageError, match="DRAW=1"):
        _ = with_passages([row], [question(1).item], [shorter])


@pytest.mark.parametrize(
    ("answer", "loose"),
    [
        ("Masz 7 dni.", set[str]()),
        ("Masz 14 dni.", {"14"}),
        ("Pytanie 1: masz 7 dni.", set[str]()),
        ("Do 1 000 zł i 7 dni.", {"1000"}),
    ],
)
def test_a_number_that_neither_the_quote_nor_the_question_has(answer: str, loose: set[str]) -> None:
    assert loose_numbers(question(1), record(answer)) == loose


def test_a_right_quote_with_a_wrong_number_is_refused_and_shown() -> None:
    good, wrong = record("Masz 7 dni."), record("Masz 14 dni.")
    assert is_passed(question(1), good)
    assert not is_passed(question(1), wrong)
    [shown] = refused([question(1), question(1)], [good, wrong])
    assert "given: Masz 14 dni." in shown
    assert "numbers from nowhere: 14" in shown


def test_an_answer_to_a_question_that_the_terms_do_not_answer_is_refused() -> None:
    assert not is_passed(question(1, answered=False), record("Masz 7 dni."))


async def test_the_gate_asks_again_every_time_and_can_write_the_prompt_in_another_way(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts: list[str] = []

    async def reply(_model: object, sent: list[Message], *_: object) -> AsyncGenerator[str]:
        prompts.append(sent[0]["content"])
        yield '{"sentences":[1],"answer":"Masz 7 dni."}'

    def write(_question: str, _passages: Sequence[Chunk], _titles: object) -> list[Message]:
        return [{"role": "system", "content": "short"}, {"role": "user", "content": "?"}]

    monkeypatch.setattr(comparison, "reply_pieces", reply)
    source = Source.model_construct(id="pzu-auto", title="PZU", disputed=())
    model = AnswerModel("local/model", 5, api_base="http://127.0.0.1:1")
    for _ in range(2):
        [given] = await replies(model, [question(1)], [source], write)
        assert is_passed(question(1), given)
    assert prompts == ["short", "short"]


@pytest.mark.parametrize(("wrong", "code"), [(0, 0), (1, 0), (2, 1), (20, 1)])
def test_ci_stops_below_the_limit(wrong: int, code: int, monkeypatch: pytest.MonkeyPatch) -> None:
    questions = [question(number) for number in range(1, 21)]

    async def given(*_: object) -> list[Record]:
        answers = ["W ciągu 9 dni."] * wrong + ["W ciągu 7 dni."] * (20 - wrong)
        return [
            record(answer).model_copy(update={"id": q.item.id})
            for q, answer in zip(questions, answers, strict=True)
        ]

    sources: list[Source] = []
    monkeypatch.setattr(gate, "load_gate", lambda: (questions, sources))
    monkeypatch.setattr(gate, "replies", given)
    assert gate.main([]) == code


def test_a_number_from_a_passage_that_is_not_quoted_comes_from_nowhere() -> None:
    both = Question(question(1).item, [CHUNK, OTHER])
    assert loose_numbers(both, record("W ciągu 7 dni, franszyza 500 zł.")) == {"500"}


def test_the_hash_tells_apart_the_same_text_in_another_place() -> None:
    """The model reads the title and the variant too."""
    elsewhere = replace(CHUNK, document="uniqa-auto")
    variant = replace(CHUNK, variant="Komfort")
    assert len({hash_of(CHUNK), hash_of(elsewhere), hash_of(variant)}) == 3


async def test_a_slow_reply_is_asked_again_and_a_second_slow_one_is_not_good(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Not even where silence is right: nobody said that the terms do not answer."""
    tries: list[str] = []

    async def slow(_model: object, asked: Question, *_: object, request: str) -> Record:
        assert request == "gate"
        tries.append(asked.item.id)
        if asked.item.id != "q001" or tries.count("q001") == 1:
            raise TimeoutError
        return record("W ciągu 7 dni.")

    def no_prompt(_question: str, _passages: Sequence[Chunk], _titles: object) -> list[Message]:
        return []

    monkeypatch.setattr(gate, "ask_model", slow)
    questions = [question(1), question(2), question(3, answered=False)]
    given = await replies(AnswerModel("local/model", 5), questions, [], no_prompt)
    assert [is_passed(q, r) for q, r in zip(questions, given, strict=True)] == [True, False, False]
    assert sorted(tries) == ["q001", "q001", "q002", "q002", "q003", "q003"]


def test_a_new_draw_asks_no_model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    async def none() -> tuple[list[Question], list[Source]]:
        return [], []

    def no_rows(_: object) -> list[Row]:
        return []

    def paid(*_: object) -> None:
        raise AssertionError("the paid gate ran")

    monkeypatch.setattr(gate, "ROOT", tmp_path)
    monkeypatch.setattr(gate, "GATE", tmp_path / "gate.jsonl")
    monkeypatch.setattr(gate, "load_questions", none)
    monkeypatch.setattr(gate, "draw", no_rows)
    monkeypatch.setattr(gate, "load_gate", paid)
    assert gate.main(["--draw"]) == 0


def test_the_gate_asks_the_model_that_the_service_answers_with(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = AnswerModel("local/other", 5)
    asked: list[AnswerModel] = []

    async def given(model: AnswerModel, *_: object) -> list[Record]:
        asked.append(model)
        return []

    nothing: tuple[list[Question], list[Source]] = ([], [])
    monkeypatch.setattr(gate, "load_gate", lambda: nothing)
    monkeypatch.setattr(gate, "replies", given)
    monkeypatch.setattr(gate, "ANSWERS_WITH", other)
    gate.main([])
    assert asked == [other]
