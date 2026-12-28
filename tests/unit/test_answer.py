"""One question with models that answer, hang, break off or make a quote up."""

import asyncio
import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing

import pytest

from konsultant_ai.answering import answer as answering
from konsultant_ai.answering.answer import Done, Event, Failed, NoAnswer, Text, Write, answer
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Citation
from konsultant_ai.retrieval.chunking import Chunk

PASSAGE = Chunk("oc", "Masz 7 dni na zgłoszenie szkody.", "", ((0, 3),))
CITATION = Citation("oc", "", 3, PASSAGE.text)
QUOTE = json.dumps(PASSAGE.text, ensure_ascii=False)
GOOD = [f'{{"quotes":[{{"passage":1,"text":{QUOTE}}}],', '"answer":"Masz ', '7 dni."}']
FALSE = ['{"quotes":[{"passage":1,"text":"Masz 14 dni."}],', '"answer":"Masz ', '14 dni."}']


class Search:
    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        assert (question, documents) == ("Ile mam dni?", {"oc"})
        return [PASSAGE]


class Model:
    """Writes the pieces, then ends, hangs or fails."""

    def __init__(self, pieces: list[str], hangs: bool = False, fails: bool = False) -> None:
        self.pieces: list[str] = pieces
        self.hangs: bool = hangs
        self.fails: bool = fails
        self.asked: int = 0
        self.closed: int = 0

    async def __call__(self, _messages: Sequence[Message]) -> AsyncGenerator[str]:
        self.asked += 1
        try:
            for piece in self.pieces:
                yield piece
            if self.hangs:
                await asyncio.Event().wait()
            if self.fails:
                raise ConnectionError("the provider is gone")
        finally:
            self.closed += 1


@pytest.fixture(autouse=True)
def short_deadlines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(answering, "FIRST_WORDS_S", 0.05)
    monkeypatch.setattr(answering, "PAUSE_S", 0.05)


async def events(*models: Write) -> list[Event]:
    asked = answer("Ile mam dni?", {"oc"}, Search(), models, {"oc": "Ustawa"})
    return [event async for event in asked]


async def test_the_answer_streams_and_ends_with_its_citations() -> None:
    assert await events(Model(GOOD)) == [Text("Masz "), Text("7 dni."), Done([CITATION])]


@pytest.mark.parametrize(
    "first",
    [
        Model([], fails=True),
        Model([], hangs=True),
        Model(GOOD[:1], fails=True),  # broke off inside its quotes: the customer saw nothing yet
        Model(GOOD[:1], hangs=True),
        Model(["Masz 7 dni."]),  # not the shape that was asked for
    ],
)
async def test_the_backup_answers_when_the_first_model_shows_nothing(first: Model) -> None:
    backup = Model(GOOD)
    assert await events(first, backup) == [Text("Masz "), Text("7 dni."), Done([CITATION])]
    assert (first.closed, backup.closed) == (1, 1)


@pytest.mark.parametrize(
    "first", [Model(GOOD[:2], fails=True), Model(GOOD[:2], hangs=True), Model(GOOD[:2])]
)
async def test_after_the_first_words_a_failure_is_said_and_no_other_model_goes_on(
    first: Model,
) -> None:
    backup = Model(GOOD)
    assert await events(first, backup) == [Text("Masz "), Failed(after_words=True)]
    assert backup.asked == 0


async def test_when_every_model_fails_the_customer_hears_it() -> None:
    down = Model([], fails=True)
    assert await events(down, down) == [Failed(after_words=False)]


async def test_when_the_search_hangs_the_customer_hears_it(monkeypatch: pytest.MonkeyPatch) -> None:
    class Hanging:
        async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
            await asyncio.Event().wait()
            raise AssertionError((question, documents))

    monkeypatch.setattr(answering, "SEARCH_S", 0.05)
    model = Model(GOOD)
    asked = answer("Ile mam dni?", {"oc"}, Hanging(), [model], {"oc": "Ustawa"})
    assert [event async for event in asked] == [Failed(after_words=False)]
    assert model.asked == 0


@pytest.mark.parametrize(
    ("pieces", "reason"),
    [(FALSE, "false_quote"), (['{"quotes":[],"answer":""}'], "not_in_terms")],
)
async def test_without_a_quote_there_is_no_answer_and_no_second_opinion(
    pieces: list[str], reason: str
) -> None:
    backup = Model(GOOD)
    [event] = await events(Model(pieces), backup)
    assert isinstance(event, NoAnswer)
    assert event.reason == reason
    assert backup.asked == 0


async def test_a_customer_who_leaves_stops_the_model() -> None:
    model = Model(GOOD, hangs=True)
    asked = answer("Ile mam dni?", {"oc"}, Search(), [model], {"oc": "Ustawa"})
    async with aclosing(asked):
        assert await anext(asked) == Text("Masz ")
    assert model.closed == 1
