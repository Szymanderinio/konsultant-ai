"""`/conversations`: what a chat window gets over SSE. What the agent does is in `test_agent.py`."""

import json
import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import SecretStr
from starlette.requests import Request

from konsultant_ai.agent.agent import Agent
from konsultant_ai.agent.graph import build
from konsultant_ai.agent.steps import Steps
from konsultant_ai.agent.tools import Sent
from konsultant_ai.answering.answer import Answerer, Event, Failed, Text
from konsultant_ai.answering.gateway import SONNET, GatewayModel
from konsultant_ai.answering.guard import Guard
from konsultant_ai.answering.harm import HarmFilter, Looks, Verdict
from konsultant_ai.api import app as app_module
from konsultant_ai.api.answers import CRISIS, Language, get_answerer
from konsultant_ai.api.app import create_app
from konsultant_ai.api.conversations import Started, get_agent
from konsultant_ai.config import Settings
from konsultant_ai.corpus.sources import Source
from konsultant_ai.guardrails import personal
from tests.fakes import (
    ANSWER,
    CLAIM,
    NO_TRACES,
    NOTHING_FOUND,
    POLICY,
    QUOTE,
    TODAY,
    Answered,
    Memory,
    NoSearch,
    Scripted,
    calls,
    hands_off,
    says,
    searches,
)

SOURCE = Source(
    id=QUOTE.document,
    scope="ac",
    publisher="PZU",
    title="Warunki PZU",
    url="https://example.com",
    sha256="0" * 64,
    pages=9,
)
CONSULTANT = "Czy połączyć Cię z konsultantem?"


class Chat:
    """The API with a scripted model and with memory in the place of Postgres."""

    def __init__(
        self,
        replies: Sequence[Sent],
        events: Sequence[list[Event]] = (),
        harm: Looks | None = None,
    ) -> None:
        self.records: Memory = Memory()
        steps = Steps(Scripted(list(replies)), Answered(list(events)), self.records)
        graph = build(steps, InMemorySaver())
        agent = Agent(graph, self.records, NO_TRACES, {"PZU"}, lambda: TODAY, harm=harm)
        app = create_app(Settings())
        app.dependency_overrides[get_agent] = lambda: agent
        app.dependency_overrides[get_answerer] = lambda: Answerer(
            NoSearch(), [], [SOURCE], NO_TRACES
        )
        self.client: httpx.AsyncClient = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        )
        self.url: str = ""

    async def start(self, **body: str) -> None:
        response = await self.client.post("/conversations", json={"insurer": "PZU", **body})
        assert response.status_code == 201
        started = Started.model_validate_json(response.text)
        self.url = f"/conversations/{started.id}/messages"

    async def send(self, **body: str | bool) -> list[tuple[str, dict[str, object]]]:
        if not self.url:
            await self.start()
        response = await self.client.post(self.url, json=body)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        lines = [line.partition(": ") for line in response.text.splitlines() if line]
        names = [value for name, _, value in lines if name == "event"]
        data = [json.loads(value) for name, _, value in lines if name == "data"]
        return list(zip(names, data, strict=True))


async def test_an_answer_from_the_terms_is_announced_and_has_its_quote() -> None:
    [checking, *text, (name, data)] = await Chat([searches()], [ANSWER]).send(text="Ile mam dni?")
    assert checking == ("checking", {"text": "Sprawdzam w warunkach Twojego ubezpieczenia."})
    assert text == [("text", {"text": "Masz "}), ("text", {"text": "7 dni."})]
    under = {"title": "Warunki PZU", "variant": "", "page": 3, "quote": QUOTE.text}
    assert (name, data) == ("done", {"citations": [under]})


async def test_a_claim_is_shown_with_its_data_and_then_gets_its_number() -> None:
    chat = Chat([calls(("open_claim", CLAIM)), calls(("open_claim", CLAIM))])
    question = {"text": "Sprawdź dane. Czy zgłosić tę szkodę?", **CLAIM}
    assert await chat.send(text="Zgłoś szkodę") == [("confirm", question)]
    sentence = "Szkoda jest zgłoszona. Jej numer to SZK-000001."
    assert await chat.send(confirm=True) == [("opened", {"text": sentence, "number": "SZK-000001"})]
    await chat.send(text="Zgłoś jeszcze raz")
    [(name, data)] = await chat.send(text="tak")
    assert name == "opened"
    assert data["text"] == (
        "Szkoda z tego dnia jest już zgłoszona. Jej numer to SZK-000001. "
        "Jeśli to było inne zdarzenie, napisz, że chcesz rozmawiać z konsultantem."
    )


async def test_the_reason_of_an_offer_and_of_a_hand_off_is_said_first() -> None:
    chat = Chat([searches(), searches(), hands_off("upset")], [NOTHING_FOUND] * 2)
    [_, (offer, why)] = await chat.send(text="A?")
    [_, (handed_off, now)] = await chat.send(text="B?")
    assert offer == "offer"
    assert str(why["text"]).endswith(CONSULTANT)
    assert str(why["text"]) != CONSULTANT
    assert handed_off == "handed_off"
    assert now["text"] == str(why["text"]).replace(CONSULTANT, "Łączę Cię z konsultantem.")


class Notices:
    def __init__(self, harm: Verdict) -> None:
        self.harm: Verdict = harm

    async def look(self, said: str, conversation: uuid.UUID | None = None) -> Verdict:
        assert said
        assert conversation
        return self.harm


@pytest.mark.parametrize(
    ("language", "connects"),
    [("pl", "Łączę Cię z konsultantem."), ("en", "I'm connecting you with a consultant.")],
)
async def test_a_crisis_gets_the_numbers_to_call_and_a_consultant(
    language: Language, connects: str
) -> None:
    replies = [says("Przykro mi."), hands_off("customer_asked")]
    chat = Chat(replies, harm=Notices("crisis"))
    await chat.start(language=language)
    assert await chat.send(text="Nie chcę już żyć") == [
        ("crisis", {"text": CRISIS[language]}),
        ("handed_off", {"text": connects}),
    ]


async def test_a_threat_gets_an_offer_and_then_a_consultant() -> None:
    chat = Chat([says("Spokojnie.")] * 3, harm=Notices("threat"))
    sentence = "Nie mogę odpowiedzieć na tę wiadomość."
    assert await chat.send(text="Spalę was") == [("offer", {"text": f"{sentence} {CONSULTANT}"})]
    connecting = {"text": f"{sentence} Łączę Cię z konsultantem."}
    assert await chat.send(text="Spalę was") == [("handed_off", connecting)]


@pytest.mark.parametrize(
    ("language", "sorry", "ask", "connects"),
    [
        ("pl", "Nie mogę teraz odpowiedzieć.", CONSULTANT, "Łączę Cię z konsultantem."),
        ("en", "I can't answer right now.", "Shall I connect", "I'm connecting you with a"),
    ],
)
@pytest.mark.parametrize("fails", ["masking", "harm"])
async def test_a_message_that_nobody_checked_gets_the_numbers_to_call(
    fails: str,
    language: Language,
    sorry: str,
    ask: str,
    connects: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chat = Chat([says("Słucham.")] * 3, harm=Notices("unchecked" if fails == "harm" else "none"))
    if fails == "masking":
        monkeypatch.setattr(personal, "mask", None)
    await chat.start(language=language)
    for name, end in [("offer", ask), ("handed_off", connects)]:
        [(event, data)] = await chat.send(text="Żegnajcie")
        text = str(data["text"])
        assert event == name
        assert text.startswith(sorry)
        assert "112" in text
        assert "116 123" in text
        assert end in text


async def test_words_that_broke_off_are_taken_back() -> None:
    [_, _, (name, data)] = await Chat(
        [searches()], [[Text("Masz "), Failed(after_words=True)]]
    ).send(text="A?")
    assert name == "offer"
    assert "nie kieruj się tym, co widać wyżej" in str(data)


async def test_the_fixed_sentences_follow_the_language_of_the_window() -> None:
    chat = Chat([says("Of course."), hands_off("customer_asked")])
    await chat.start(language="en")
    assert await chat.send(text="Can you help?") == [("said", {"text": "Of course."})]
    connecting = {"text": "I'm connecting you with a consultant."}
    assert await chat.send(text="A person, please") == [("handed_off", connecting)]


async def test_a_message_that_cannot_be_answered_is_refused_before_the_stream() -> None:
    chat = Chat([hands_off("customer_asked")])
    unknown = await chat.client.post(f"/conversations/{uuid.uuid4()}/messages", json={"text": "?"})
    assert unknown.status_code == 404
    await chat.start()
    assert (await chat.client.post(chat.url, json={"confirm": True})).status_code == 409
    await chat.send(text="Daj człowieka")
    assert (await chat.client.post(chat.url, json={"text": "Halo?"})).status_code == 409


async def test_the_second_message_at_the_same_moment_is_refused() -> None:
    chat = Chat([])
    await chat.start()
    chat.records.busy.update(chat.records.conversations)
    assert (await chat.client.post(chat.url, json={"text": "Halo"})).status_code == 409


@pytest.mark.parametrize(
    "body", [{}, {"text": ""}, {"text": "a" * 1001}, {"text": "tak", "confirm": True}]
)
async def test_a_message_is_a_text_or_a_button(body: dict[str, str | bool]) -> None:
    chat = Chat([])
    await chat.start()
    assert (await chat.client.post(chat.url, json=body)).status_code == 422


async def test_a_conversation_needs_an_insurer_that_the_assistant_knows() -> None:
    response = await Chat([]).client.post("/conversations", json={"insurer": "Warta"})
    assert response.status_code == 422
    assert "PZU" in response.text


async def test_a_policy_system_that_is_down_does_not_open_a_claim() -> None:
    chat = Chat([calls(("open_claim", CLAIM)), says("Spróbować jeszcze raz?")])
    chat.records.broken = {"policy"}
    assert await chat.send(text=f"Zgłoś szkodę, {POLICY.number}") == [
        ("said", {"text": "Spróbować jeszcze raz?"})
    ]


async def test_when_the_store_breaks_in_the_middle_the_customer_is_told() -> None:
    chat = Chat([hands_off("customer_asked")])
    chat.records.broken = {"hand_off"}
    [(name, data)] = await chat.send(text="Daj człowieka")
    assert name == "offer"
    assert CONSULTANT in str(data)


async def test_the_no_button_does_not_open_the_claim() -> None:
    chat = Chat([calls(("open_claim", CLAIM)), says("Co zmienić?")])
    await chat.send(text="Zgłoś szkodę")
    assert await chat.send(confirm=False) == [("said", {"text": "Co zmienić?"})]
    assert chat.records.claims == {}


async def test_the_customer_is_not_told_that_a_claim_is_saved_when_nobody_knows() -> None:
    chat = Chat([calls(("open_claim", CLAIM))])
    chat.records.broken = {"open_claim"}
    await chat.send(text="Zgłoś szkodę")
    unknown = f"Nie mam potwierdzenia, że zgłoszenie się zapisało. {CONSULTANT}"
    assert await chat.send(confirm=True) == [("offer", {"text": unknown})]


async def test_an_angry_customer_reads_only_the_question() -> None:
    assert await Chat([hands_off("upset")]).send(text="Skandal") == [
        ("offer", {"text": CONSULTANT})
    ]


async def test_a_claim_is_reported_in_the_language_of_the_window() -> None:
    chat = Chat([calls(("open_claim", CLAIM))])
    await chat.start(language="en")
    await chat.send(text="Report it")
    [(_, data)] = await chat.send(text="yes")
    assert data["text"] == "The claim is reported. Its number is SZK-000001."


async def test_without_a_free_connection_a_new_conversation_is_told_to_try_again() -> None:
    chat = Chat([])
    chat.records.full = True
    response = await chat.client.post("/conversations", json={"insurer": "PZU"})
    assert response.status_code == 503


async def test_postgres_that_breaks_when_a_new_conversation_is_saved_is_a_503() -> None:
    chat = Chat([])
    chat.records.broken = {"start"}
    response = await chat.client.post("/conversations", json={"insurer": "PZU"})
    assert response.status_code == 503


async def test_a_lock_that_is_lost_after_the_answer_changes_nothing(
    caplog: pytest.LogCaptureFixture,
) -> None:
    chat = Chat([calls(("open_claim", CLAIM)), calls(("open_claim", CLAIM))])
    await chat.start()
    chat.records.broken = {"end of turn"}
    assert [name for name, _ in await chat.send(text="Zgłoś szkodę")] == ["confirm"]
    assert "a turn did not end cleanly: OperationalError" in caplog.messages


async def test_a_yes_that_postgres_did_not_hear_can_be_given_again() -> None:
    chat = Chat([calls(("open_claim", CLAIM))])
    await chat.start()
    await chat.send(text="Zgłoś szkodę")
    chat.records.broken = {"originals"}
    assert (await chat.client.post(chat.url, json={"confirm": True})).status_code == 503
    assert not chat.records.claims
    chat.records.broken = set()
    assert [name for name, _ in await chat.send(confirm=True)] == ["opened"]


async def test_the_agent_gets_every_part_of_the_service(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each part has tests of its own, and a missing wire between them breaks none of those."""
    key, where = SecretStr("the-key"), "postgresql://the-database"
    guard, harm = Guard(key, NO_TRACES), HarmFilter(key, NO_TRACES)
    answerer = Answerer(NoSearch(), [], [SOURCE], NO_TRACES, guard, harm)
    the_agent = object()
    given: list[tuple[tuple[object, ...], dict[str, object]]] = []

    @asynccontextmanager
    async def opens_answerer(_settings: Settings) -> AsyncGenerator[Answerer]:
        yield answerer

    @asynccontextmanager
    async def opens_agent(*parts: object, **named: object) -> AsyncGenerator[object]:
        given.append((parts, named))
        yield the_agent

    monkeypatch.setattr(app_module, "open_agent", opens_agent)
    app = create_app(Settings(anthropic_api_key=key, postgres_dsn=SecretStr(where)), opens_answerer)
    async with app.router.lifespan_context(app):
        request = Request({"type": "http", "app": app})
        assert get_agent(request) is the_agent
        assert get_answerer(request) is answerer
    parts = (where, GatewayModel(SONNET, key), answerer, {"PZU"}, NO_TRACES)
    assert given == [(parts, {"guard": guard, "harm": harm})]
