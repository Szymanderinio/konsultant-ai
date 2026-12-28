"""`POST /answers`: what a chat window gets over SSE."""

import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
import pytest

from konsultant_ai.answering.answer import Answerer
from konsultant_ai.answering.gateway import Call
from konsultant_ai.answering.prompt import Message
from konsultant_ai.api.answers import get_answerer
from konsultant_ai.api.app import create_app
from konsultant_ai.config import Settings
from konsultant_ai.corpus.sources import Disputed, Source
from konsultant_ai.retrieval.chunking import Chunk
from tests.fakes import NO_TRACES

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

    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        self.documents = documents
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
