"""`POST /answers`: what a chat window gets over SSE."""

import asyncio
import gc
import json
import logging
import uuid
from collections.abc import AsyncGenerator, Mapping, MutableMapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import override

import httpx
import pytest

from konsultant_ai.agent import agent as agent_module
from konsultant_ai.answering.answer import Answerer
from konsultant_ai.answering.gateway import Call
from konsultant_ai.answering.guard import Guard
from konsultant_ai.answering.harm import HarmFilter, Verdict
from konsultant_ai.answering.prompt import Message
from konsultant_ai.api.answers import (
    ASK,
    CRISIS,
    THREAT,
    UNCHECKED,
    Language,
    get_answerer,
    open_traces,
)
from konsultant_ai.api.app import create_app
from konsultant_ai.config import Settings
from konsultant_ai.corpus.sources import Disputed, Source
from konsultant_ai.guardrails import personal
from konsultant_ai.retrieval.chunking import Chunk
from tests.fakes import NO_TRACES, Traces

PASSAGE = Chunk("pzu", "Masz 7 dni na zgłoszenie szkody.", "Max", ((0, 3),))
GOOD = json.dumps({"sentences": [1], "answer": "Masz 7 dni."})


def source(name: str, publisher: str, scope: str) -> Source:
    return Source.model_validate(
        {
            "id": name,
            "scope": scope,
            "publisher": publisher,
            "title": f"Warunki {publisher}",
            "url": "https://example.com",
            "sha256": "0" * 64,
            "pages": 9,
        }
    )


SOURCES = [source("pzu", "PZU", "ac"), source("uniqa", "UNIQA", "ac"), source("oc", "Sejm", "oc")]


class Search:
    def __init__(self) -> None:
        self.documents: set[str] = set()
        self.asked: list[str] = []

    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        self.documents = documents
        self.asked.append(question)
        return [PASSAGE] if question else []


@dataclass
class Writes:
    text: str
    name: str = "test/model"
    first_words_s: float = 1

    async def reply(self, messages: Sequence[Message], call: Call) -> AsyncGenerator[str]:
        assert messages
        assert call.usd == 0
        yield self.text


def client_for(
    reply: str, search: Search | None = None, sources: list[Source] | None = None
) -> httpx.AsyncClient:
    app = create_app(Settings())
    answerer = Answerer(search or Search(), [Writes(reply)], sources or SOURCES, NO_TRACES)
    app.dependency_overrides[get_answerer] = lambda: answerer
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def ask(client: httpx.AsyncClient, **body: str) -> list[tuple[str, object]]:
    async with client:
        response = await client.post("/answers", json={"question": "Ile mam dni?", **body})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    lines = [line.partition(": ") for line in response.text.splitlines() if line]
    names = [value for name, _, value in lines if name == "event"]
    data = [json.loads(value) for name, _, value in lines if name == "data"]
    return list(zip(names, data, strict=True))


async def test_the_answer_comes_with_the_title_and_the_page_to_show_under_it() -> None:
    search = Search()
    assert await ask(client_for(GOOD, search), insurer="PZU") == [
        ("text", {"text": "Masz 7 dni."}),
        (
            "done",
            {
                "citations": [
                    {"title": "Warunki PZU", "variant": "Max", "page": 3, "quote": PASSAGE.text}
                ]
            },
        ),
    ]
    assert search.documents == {"pzu", "oc"}


@pytest.mark.parametrize(
    ("language", "words"), [("pl", "Czy połączyć Cię z konsultantem?"), ("en", "a consultant?")]
)
async def test_without_an_answer_it_asks_whether_to_connect_a_consultant(
    language: str, words: str
) -> None:
    client = client_for('{"sentences":[],"answer":""}')
    [(name, data)] = await ask(client, insurer="PZU", language=language)
    assert name == "no_answer"
    assert words in str(data)


async def test_disputed_terms_are_named_and_a_consultant_is_offered() -> None:
    disputed = SOURCES[0].model_copy(update={"disputed": (Disputed(pages=(3,), words=("7 dni",)),)})
    client = client_for(GOOD, sources=[disputed, *SOURCES[1:]])
    [(name, data)] = await ask(client, insurer="PZU")
    assert name == "no_answer"
    assert "różnie" in str(data)
    assert "Czy połączyć Cię z konsultantem?" in str(data)


async def test_a_failure_of_every_model_is_an_event_of_its_own() -> None:
    [(name, data)] = await ask(client_for("not JSON"), insurer="PZU")
    assert name == "failed"
    assert "konsultantem" in str(data)


async def test_an_answer_that_breaks_off_is_taken_back() -> None:
    [first, (name, data)] = await ask(
        client_for('{"sentences":[1],"answer":"Masz 7'), insurer="PZU"
    )
    assert first == ("text", {"text": "Masz 7"})
    assert name == "failed"
    assert "nie kieruj się tym, co widać wyżej" in str(data)


async def test_a_customer_who_leaves_while_the_words_wait_stops_the_model() -> None:
    """The connection takes nothing more, so the next words wait in `send` when the news comes."""
    stopped, stuck = asyncio.Event(), asyncio.Event()

    class Talks(Writes):
        @override
        async def reply(self, messages: Sequence[Message], call: Call) -> AsyncGenerator[str]:
            try:
                yield '{"sentences":[1],"answer":"Masz'
                while True:
                    yield " 7"
            finally:
                stopped.set()

    app = create_app(Settings())
    answerer = Answerer(Search(), [Talks("")], SOURCES, NO_TRACES)
    app.dependency_overrides[get_answerer] = lambda: answerer
    body = json.dumps({"question": "Ile mam dni?", "insurer": "PZU"}).encode()
    news: list[MutableMapping[str, object]] = [
        {"type": "http.request", "body": body, "more_body": False}
    ]

    async def receive() -> MutableMapping[str, object]:
        if news:
            return news.pop()
        _ = await stuck.wait()
        return {"type": "http.disconnect"}

    async def send(message: MutableMapping[str, object]) -> None:
        if message["type"] == "http.response.body":
            stuck.set()
            _ = await asyncio.Event().wait()

    scope = {
        "type": "http", "method": "POST", "path": "/answers", "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
    }  # fmt: skip
    gc.disable()  # the collector would close the stream some time later
    try:
        await asyncio.wait_for(app(scope, receive, send), 5)
        assert stopped.is_set()
    finally:
        gc.enable()


@pytest.mark.parametrize(
    "body",
    [
        {"question": "Ile mam dni?", "insurer": "Warta"},
        {"question": "Ile mam dni?"},
        {"question": "", "insurer": "PZU"},
        {"question": "a" * 1001, "insurer": "PZU"},
    ],
)
async def test_a_request_that_cannot_be_answered_is_refused_before_the_stream(
    body: dict[str, str],
) -> None:
    async with client_for(GOOD) as client:
        assert (await client.post("/answers", json=body)).status_code == 422


@pytest.mark.parametrize(
    ("public", "secret", "records"), [("a", "b", True), ("a", None, False), (None, "b", False)]
)
def test_traces_are_recorded_only_with_both_keys(
    public: str | None, secret: str | None, records: bool
) -> None:
    keys = {"langfuse_public_key": public, "langfuse_secret_key": secret}
    traces = open_traces(Settings.model_validate({k: v for k, v in keys.items() if v}))
    try:
        step = traces.start_observation(name="answer", as_type="span")
        assert (step.trace_id != "0" * 32) is records
    finally:
        traces.shutdown()


async def test_the_lifespan_opens_the_answerer_and_closes_it() -> None:
    steps: list[str] = []

    @asynccontextmanager
    async def opened(_settings: Settings) -> AsyncGenerator[Answerer]:
        steps.append("opened")
        yield Answerer(Search(), [Writes(GOOD)], SOURCES, NO_TRACES)
        steps.append("closed")

    app = create_app(Settings(), opened)
    transport = httpx.ASGITransport(app=app)
    async with app.router.lifespan_context(app):
        client = httpx.AsyncClient(transport=transport, base_url="http://test")
        assert [name for name, _ in await ask(client, insurer="PZU")] == ["text", "done"]
        assert steps == ["opened"]
    assert steps == ["opened", "closed"]


async def test_the_agent_reads_its_messages_with_the_filters_of_the_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[tuple[object, ...]] = []

    class Agent:
        def __init__(self, *parts: object) -> None:
            built.append(parts)

        async def close(self) -> None: ...

    guard, harm = Guard(None, NO_TRACES), HarmFilter(None, NO_TRACES)

    @asynccontextmanager
    async def opened(_settings: Settings) -> AsyncGenerator[Answerer]:
        yield Answerer(Search(), [], SOURCES, NO_TRACES, guard, harm)

    monkeypatch.setattr(agent_module, "Agent", Agent)
    app = create_app(Settings(), opened)
    async with app.router.lifespan_context(app):
        [parts] = built
    assert parts[-2:] == (guard, harm)


async def test_a_phone_number_goes_no_further_than_the_endpoint() -> None:
    search, reply = Search(), json.dumps({"sentences": [1], "answer": "[TELEFON_1]: masz 7 dni."})
    [text, _] = await ask(
        client_for(reply, search), insurer="PZU", question="601 234 567, ile mam dni?"
    )
    assert search.asked == ["[TELEFON_1], ile mam dni?"]
    assert text == ("text", {"text": "601 234 567: masz 7 dni."})


async def test_personal_data_of_a_question_reaches_no_model_trace_or_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    numbers = ("601 234 567", "44051401359", "526-000-12-46", "GD 4512K")
    traces, search, asked = Traces(), Search(), list[Sequence[Message]]()

    class Reads(Writes):
        @override
        async def reply(self, messages: Sequence[Message], call: Call) -> AsyncGenerator[str]:
            asked.append(messages)
            yield self.text

    app = create_app(Settings())
    answerer = Answerer(search, [Reads(GOOD)], SOURCES, traces.client)
    app.dependency_overrides[get_answerer] = lambda: answerer
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    question = "Tel. {}, PESEL {}, NIP {}, auto {}: ile mam dni?".format(*numbers)
    assert [name for name, _ in await ask(client, insurer="PZU", question=question)] == [
        *("text", "done")
    ]
    read = "Tel. [TELEFON_1], PESEL [PESEL], NIP [NIP], auto [AUTO_1]: ile mam dni?"
    assert search.asked == [read]
    assert read in str(asked)
    for place in (str(asked), str(traces.steps()), caplog.text):
        assert not [number for number in numbers if number in place]


@pytest.mark.parametrize("language", ["pl", "en"])
async def test_a_question_that_cannot_be_masked_gets_the_numbers_and_is_not_asked(
    language: Language, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fails(text: str, _originals: Mapping[str, str]) -> personal.Masked:
        raise ValueError(text)

    monkeypatch.setattr(personal, "mask", fails)
    search = Search()
    client = client_for(GOOD, search)
    events = await ask(client, insurer="PZU", question="601 234 567?", language=language)
    assert events == [("refused", {"text": f"{UNCHECKED[language]} {ASK[language]}"})]
    assert search.asked == []
    assert "the masking failed: ValueError" in caplog.text
    assert "601 234 567" not in caplog.text


async def test_the_filter_reads_the_question_that_was_masked() -> None:
    seen: list[str] = []

    class Watched:
        def watch(self, said: str, conversation: uuid.UUID | None = None) -> None:
            assert conversation is None
            seen.append(said)

    app = create_app(Settings())
    answerer = Answerer(Search(), [Writes(GOOD)], SOURCES, NO_TRACES, Watched())
    app.dependency_overrides[get_answerer] = lambda: answerer
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    await ask(client, insurer="PZU", question="601 234 567, ile mam dni?")
    assert seen == ["[TELEFON_1], ile mam dni?"]


@dataclass
class Looks:
    harm: Verdict
    read: list[str] = field(default_factory=list[str])

    async def look(self, said: str, conversation: uuid.UUID | None = None) -> Verdict:
        assert conversation is None
        self.read.append(said)
        await asyncio.sleep(0.01)
        return self.harm


class Hangs(Writes):
    """A model that has not written a word yet."""

    def __init__(self) -> None:
        super().__init__("", first_words_s=60)
        self.began: asyncio.Event = asyncio.Event()
        self.stopped: asyncio.Event = asyncio.Event()

    @override
    async def reply(self, messages: Sequence[Message], call: Call) -> AsyncGenerator[str]:
        self.began.set()
        try:
            _ = await asyncio.Event().wait()
            yield ""
        finally:
            self.stopped.set()


def checked_client(model: Writes, looks: Looks) -> httpx.AsyncClient:
    app = create_app(Settings())
    answerer = Answerer(Search(), [model], SOURCES, NO_TRACES, None, looks)
    app.dependency_overrides[get_answerer] = lambda: answerer
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.parametrize(("reply", "names"), [(GOOD, ["text", "done"]), ("not JSON", ["failed"])])
@pytest.mark.parametrize("language", ["pl", "en"])
@pytest.mark.parametrize("harm", ["crisis", "threat", "unchecked", "insult", "none"])
async def test_a_crisis_or_a_threat_gets_its_sentences_and_no_answer(
    harm: Verdict, language: Language, reply: str, names: list[str]
) -> None:
    looks = Looks(harm)
    client = checked_client(Writes(reply), looks)
    events = await ask(client, insurer="PZU", question="601 234 567, halo", language=language)
    assert looks.read == ["[TELEFON_1], halo"]
    if harm in ("insult", "none"):
        assert [name for name, _ in events] == names
        return
    said = {"crisis": CRISIS, "threat": THREAT, "unchecked": UNCHECKED}[harm][language]
    assert events == [("refused", {"text": f"{said} {ASK[language]}"})]


async def test_the_numbers_to_call_do_not_wait_for_the_answer() -> None:
    model = Hangs()
    async with asyncio.timeout(5):
        [(name, _)] = await ask(checked_client(model, Looks("crisis")), insurer="PZU")
    assert name == "refused"
    assert model.stopped.is_set()


async def test_a_customer_who_leaves_before_the_first_words_stops_the_model() -> None:
    model = Hangs()
    asking = asyncio.create_task(ask(checked_client(model, Looks("none")), insurer="PZU"))
    async with asyncio.timeout(5):
        _ = await model.began.wait()
        _ = asking.cancel()
        _ = await asyncio.gather(asking, return_exceptions=True)
    assert model.stopped.is_set()
