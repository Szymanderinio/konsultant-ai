"""What the lifespan opens: the parts of the service, in their order."""

import asyncio
from collections.abc import AsyncGenerator
from typing import override

import pytest
from langfuse import Langfuse
from pydantic import SecretStr

from konsultant_ai.answering import gateway
from konsultant_ai.answering import guard as guard_module
from konsultant_ai.answering.answer import Failed
from konsultant_ai.answering.gateway import HAIKU, AnswerModel
from konsultant_ai.api import answers as service
from konsultant_ai.config import Settings
from konsultant_ai.retrieval import terms
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.lemmas import Lemmatize
from konsultant_ai.retrieval.rerank import Points
from konsultant_ai.retrieval.vectors import Encode
from tests.fakes import Traces


async def search(*_: object) -> list[Chunk]:
    return []


def lemmatizer() -> Lemmatize:
    return lambda texts: [["a"] for _ in texts]


def reranker(_name: str) -> Points:
    return lambda _question, texts: [0.0 for _ in texts]


CLOSED = ["traces sent", "search closed", "client closed"]


@pytest.fixture(autouse=True)
def steps(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What happened, in order, with every part of the service replaced by a fake one."""
    seen: list[str] = []

    class Client:
        def __init__(self, url: str, timeout: int) -> None:
            assert (url, timeout) == (Settings().qdrant_url, terms.QDRANT_TIMEOUT_S)

        async def close(self) -> None:
            seen.append("client closed")

    class Search(terms.TermsSearch):
        @override
        def close(self) -> None:
            super().close()
            seen.append("search closed")

    def encoder(_name: str) -> Encode:
        return lambda texts: [seen.append("read") or [1.0] for _ in texts]

    async def reply_pieces(
        model: AnswerModel, _messages: object, key: SecretStr | None, *_: object
    ) -> AsyncGenerator[str]:
        seen.append(f"{model.name} with {key.get_secret_value() if key else 'no key'}")
        for nothing in ():
            yield nothing

    def open_traces(_settings: Settings) -> Langfuse:
        client = Traces().client
        monkeypatch.setattr(client, "shutdown", lambda: seen.append("traces sent"))
        return client

    parts = {
        "AsyncQdrantClient": Client,
        "TermsSearch": Search,
        "encoder": encoder,
        "lemmatizer": lemmatizer,
        "reranker": reranker,
        "open_traces": open_traces,
    }
    for name, part in parts.items():
        monkeypatch.setattr(service, name, part)
    monkeypatch.setattr(terms, "search", search)
    monkeypatch.setattr(gateway, "reply_pieces", reply_pieces)
    return seen


async def test_the_models_are_loaded_before_a_customer_and_only_the_chosen_one_is_asked(
    steps: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "ANSWERS_WITH", HAIKU)
    settings = Settings(anthropic_api_key=SecretStr("the-key"))
    async with service.open_answerer(settings) as answerer:
        assert steps == ["read"]
        given = [event async for event in answerer.answer("Ile mam dni?", "PZU")]
        assert given == [Failed(after_words=False)]
    assert steps == ["read", "read", f"{HAIKU.name} with the-key", *CLOSED]


async def test_the_traces_wait_for_a_message_that_is_still_being_checked(
    steps: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def pieces(
        _model: AnswerModel, _messages: object, key: SecretStr | None, *_: object
    ) -> AsyncGenerator[str]:
        await asyncio.sleep(0.01)
        steps.append(f"checked with {key.get_secret_value() if key else 'no key'}")
        yield '{"attack": false}'

    monkeypatch.setattr(guard_module, "reply_pieces", pieces)
    async with service.open_answerer(Settings(anthropic_api_key=SecretStr("the-key"))) as answerer:
        assert answerer.guard is not None
        answerer.guard.watch("Ile mam dni?")
    assert steps == ["read", "checked with the-key", *CLOSED]


async def test_the_filter_for_harm_has_the_key_and_the_traces_of_the_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: list[tuple[object, ...]] = []
    the_filter = object()

    def build(*parts: object) -> object:
        built.append(parts)
        return the_filter

    monkeypatch.setattr(service, "HarmFilter", build)
    async with service.open_answerer(Settings(anthropic_api_key=SecretStr("the-key"))) as answerer:
        assert built == [(SecretStr("the-key"), answerer.traces)]
        assert answerer.harm is the_filter


async def test_everything_is_closed_when_the_app_fails(steps: list[str]) -> None:
    with pytest.raises(RuntimeError):
        async with service.open_answerer(Settings()):
            raise RuntimeError
    assert steps == ["read", *CLOSED]
