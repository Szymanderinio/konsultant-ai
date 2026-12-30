"""One question with models that answer, hang, break off or point at nothing."""

import asyncio
import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from datetime import UTC, datetime
from typing import cast

import pytest
from langfuse import Langfuse

from konsultant_ai.answering import answer as answering
from konsultant_ai.answering import breaker
from konsultant_ai.answering.answer import Answerer, Done, Event, Failed, NoAnswer, Text
from konsultant_ai.answering.breaker import FAILURES
from konsultant_ai.answering.gateway import Call
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Citation
from konsultant_ai.corpus.sources import Disputed, Source
from konsultant_ai.retrieval.chunking import Chunk
from tests.fakes import NO_TRACES, Traces

PASSAGE = Chunk("oc", "Masz 7 dni na zgłoszenie szkody.", "", ((0, 3),))
CITATION = Citation("oc", "", 3, PASSAGE.text)
STATUTE = Source(
    id="oc",
    scope="oc",
    publisher="Sejm",
    title="Ustawa",
    url="https://example.com",
    sha256="0" * 64,
    pages=9,
)
GOOD = ['{"sentences":[1],', '"answer":"Masz ', '7 dni."}']
NO_SUCH = ['{"sentences":[1,17],', '"answer":"Masz ', '14 dni."}']


class Search:
    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        assert (question, documents) == ("Ile mam dni?", {"oc"})
        return [PASSAGE]


class Model:
    """Writes the pieces, then ends, hangs or fails."""

    name: str = "test/model"
    first_words_s: float = 0.05

    def __init__(
        self, pieces: list[str], hangs: bool = False, fails: bool = False, pause: float = 0
    ) -> None:
        self.pieces: list[str] = pieces
        self.pause: float = pause
        self.hangs: bool = hangs
        self.fails: bool = fails
        self.asked: int = 0
        self.closed: int = 0

    async def reply(self, messages: Sequence[Message], call: Call) -> AsyncGenerator[str]:
        assert messages[-1]["content"].endswith("<question>Ile mam dni?</question>")
        self.asked += 1
        try:
            for piece in self.pieces:
                await asyncio.sleep(self.pause)
                yield piece
            call.usd, call.tokens_in, call.tokens_out = 0.5, 100, 7  # the last thing in a stream
            if self.hangs:
                await asyncio.Event().wait()
            if self.fails:
                raise ConnectionError("the provider is gone")
        finally:
            self.closed += 1


@pytest.fixture(autouse=True)
def short_deadlines(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(answering, "PAUSE_S", 0.05)


DISPUTED = STATUTE.model_copy(
    update={"disputed": (Disputed(pages=(3,), words=("na zgłoszenie",)),)}
)


def ask(search: answering.Search, *models: Model, traces: Langfuse = NO_TRACES):
    return Answerer(search, models, [STATUTE], traces).answer("Ile mam dni?", "PZU")


async def events(*models: Model) -> list[Event]:
    return [event async for event in ask(Search(), *models)]


async def test_the_answer_streams_and_ends_with_its_citations() -> None:
    assert await events(Model(GOOD)) == [Text("Masz "), Text("7 dni."), Done([CITATION])]


@pytest.mark.parametrize(
    "first",
    [
        Model([], fails=True),
        Model([], hangs=True),
        Model(GOOD[:1], fails=True),  # broke off after its sentences: the customer saw nothing yet
        Model(GOOD[:1], hangs=True),
        Model(["Masz 7 dni."]),  # not the shape that was asked for
        Model(NO_SUCH),
        Model(['{"sentences":[1],', '"answer":" "}']),
        Model(['{"sentences":[1', *[",1"] * 20, '],"answer":"Masz 7 dni."}'], pause=0.01),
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


async def test_a_long_answer_may_take_longer_than_its_first_words() -> None:
    long = Model(['{"sentences":[1],"answer":"Masz', *[" 7"] * 20, '"}'], pause=0.01)
    given = await events(long)
    assert (len(given), given[-1]) == (22, Done([CITATION]))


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
    assert [event async for event in ask(Hanging(), model)] == [Failed(after_words=False)]
    assert model.asked == 0


async def test_without_a_sentence_there_is_no_answer_and_no_second_opinion() -> None:
    backup = Model(GOOD)
    assert await events(Model(['{"sentences":[],"answer":""}']), backup) == [
        NoAnswer("not_in_terms")
    ]
    assert backup.asked == 0


async def test_a_model_that_keeps_failing_is_not_asked_for_a_while() -> None:
    down, backup = Model([], fails=True), Model(GOOD)
    answerer = Answerer(Search(), [down, backup], [STATUTE], NO_TRACES)
    for _ in range(FAILURES + 2):
        given = [event async for event in answerer.answer("Ile mam dni?", "PZU")]
        assert given[-1] == Done([CITATION])
    assert (down.asked, backup.asked) == (FAILURES, FAILURES + 2)


async def test_a_slow_model_is_tried_again_with_one_question_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(breaker, "ASIDE_S", 0)
    down, backup = Model([], hangs=True), Model(GOOD)
    answerer = Answerer(Search(), [down, backup], [STATUTE], NO_TRACES)

    async def ask_once() -> Event:
        return [event async for event in answerer.answer("Ile mam dni?", "PZU")][-1]

    for _ in range(FAILURES):
        _ = await ask_once()
    assert await asyncio.gather(ask_once(), ask_once()) == [Done([CITATION])] * 2
    assert down.asked == FAILURES + 1


@pytest.mark.parametrize(
    ("pieces", "source"),
    [
        (GOOD, STATUTE),
        (['{"sentences":[],"answer":""}'], STATUTE),
        (NO_SUCH, STATUTE),
        (GOOD, DISPUTED),
    ],
)
async def test_a_model_that_wrote_something_has_not_failed(
    pieces: list[str], source: Source
) -> None:
    model = Model(pieces)
    answerer = Answerer(Search(), [model], [source], NO_TRACES)

    async def ask_again(times: int, fails: bool) -> None:
        model.pieces, model.fails = ([] if fails else pieces), fails
        for _ in range(times):
            _ = [event async for event in answerer.answer("Ile mam dni?", "PZU")]

    await ask_again(FAILURES - 1, fails=True)
    await ask_again(1, fails=False)
    await ask_again(FAILURES - 1, fails=True)
    await ask_again(1, fails=False)
    assert model.asked == 2 * FAILURES


async def test_the_price_of_an_answer_that_is_not_there_is_in_the_trace() -> None:
    traces = Traces()
    honest = Model(['{"sentences":[],', '"answer":""}'])
    answerer = Answerer(Search(), [honest], [STATUTE], traces.client)
    given = [event async for event in answerer.answer("Ile mam dni?", "PZU")]
    assert given == [NoAnswer("not_in_terms")]
    reply = traces.steps()["reply"]
    assert reply["langfuse.observation.usage_details"] == '{"input": 100, "output": 7}'


async def test_terms_that_contradict_themselves_are_not_quoted_to_the_customer() -> None:
    model, backup, traces = Model(GOOD), Model(GOOD), Traces()
    answerer = Answerer(Search(), [model, backup], [DISPUTED], traces.client)
    given = [event async for event in answerer.answer("Ile mam dni?", "PZU")]
    assert given == [NoAnswer("disputed")]
    assert (model.closed, backup.asked) == (1, 0)
    assert ending(traces) == {"ending": "disputed", "answer": "", "citations": []}


@pytest.mark.parametrize(
    ("pages", "words"), [((4,), ("na zgłoszenie",)), ((3,), ("auto zastępcze",))]
)
async def test_another_page_or_other_words_of_a_disputed_document_are_quoted(
    pages: tuple[int, ...], words: tuple[str, ...]
) -> None:
    source = STATUTE.model_copy(update={"disputed": (Disputed(pages=pages, words=words),)})
    answerer = Answerer(Search(), [Model(GOOD)], [source], NO_TRACES)
    given = [event async for event in answerer.answer("Ile mam dni?", "PZU")]
    assert given[-1] == Done([CITATION])


async def test_a_customer_who_leaves_stops_the_model() -> None:
    model, traces = Model(GOOD, hangs=True), Traces()
    async with aclosing(ask(Search(), model, traces=traces.client)) as asked:
        assert await anext(asked) == Text("Masz ")
    assert model.closed == 1
    assert ending(traces) == {"ending": "the customer left", "answer": "Masz ", "citations": []}


def ending(traces: Traces) -> object:
    return output(traces.steps()["answer"])


def output_text(step: dict[str, object]) -> str:
    return str(step["langfuse.observation.output"])


def output(step: dict[str, object]) -> object:
    return cast(object, json.loads(output_text(step)))


async def test_the_trace_keeps_the_quote_the_price_and_what_was_found() -> None:
    traces = Traces()
    asked = ask(Search(), Model(GOOD), traces=traces.client)
    came = [(type(event), datetime.now(UTC)) async for event in asked]
    assert [event for event, _ in came] == [Text, Text, Done]

    steps = traces.steps()
    assert list(steps) == ["search", "reply", "answer"]
    assert output(steps["search"]) == [
        {
            "document": "oc",
            "text": PASSAGE.text,
            "variant": "",
            "pages": [[0, 3]],
            "title": 0,
            "items": [],
        }
    ]
    reply = steps["reply"]
    assert reply["langfuse.observation.model.name"] == "test/model"
    assert output_text(reply) == "".join(GOOD)
    assert reply["langfuse.observation.cost_details"] == '{"total": 0.5}'
    assert reply["langfuse.observation.usage_details"] == '{"input": 100, "output": 7}'
    first_words = cast(str, json.loads(str(reply["langfuse.observation.completion_start_time"])))
    assert datetime.fromisoformat(first_words) <= came[0][1]
    quoted = [{"document": "oc", "variant": "", "page": 3, "text": PASSAGE.text}]
    said = {"ending": "answered", "answer": "Masz 7 dni.", "citations": quoted}
    assert ending(traces) == said


async def test_a_reply_that_was_not_read_to_its_end_has_no_price() -> None:
    traces = Traces()
    asked = ask(Search(), Model(GOOD[:2], fails=True), traces=traces.client)
    async with aclosing(asked):
        assert await anext(asked) == Text("Masz ")
    reply = traces.steps()["reply"]
    assert output_text(reply) == "".join(GOOD[:2])
    assert not [name for name in reply if "usage" in name or "cost" in name]


async def test_a_failure_is_named_without_its_message(caplog: pytest.LogCaptureFixture) -> None:
    traces = Traces()
    asked = ask(Search(), Model([], fails=True), traces=traces.client)
    assert [event async for event in asked] == [Failed(after_words=False)]

    reply = traces.steps()["reply"]
    assert reply["langfuse.observation.level"] == "ERROR"
    assert reply["langfuse.observation.status_message"] == "ConnectionError"
    assert "the provider is gone" not in str(traces.steps())
    assert caplog.messages == ["test/model failed: ConnectionError"]
