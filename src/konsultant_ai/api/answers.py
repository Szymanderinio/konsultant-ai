"""`POST /answers`: one question of a customer, the answer over SSE.

Events: `text` (the next words), then `done` with what to show under the answer; or `no_answer`,
`failed` or `refused` (a crisis, a threat, or the check for them failed), each with the sentences
that the customer reads.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from langfuse import Langfuse
from pydantic import BaseModel, Field
from qdrant_client import AsyncQdrantClient

from konsultant_ai.answering.answer import Answerer, Done, Event, Failed, NoAnswer, Text
from konsultant_ai.answering.gateway import ANSWERS_WITH, GatewayModel
from konsultant_ai.answering.guard import Guard
from konsultant_ai.answering.harm import HarmFilter, looking
from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.guardrails.personal import hide, put_back
from konsultant_ai.retrieval.lemmas import lemmatizer
from konsultant_ai.retrieval.models import BGE_M3, encoder
from konsultant_ai.retrieval.rerank import BGE, reranker
from konsultant_ai.retrieval.terms import QDRANT_TIMEOUT_S, TermsSearch

log = logging.getLogger(__name__)

LANGFUSE_TIMEOUT_S = 5

type Language = Literal["pl", "en"]

ASK: dict[Language, str] = {
    "pl": "Czy połączyć Cię z konsultantem?",
    "en": "Shall I connect you with a consultant?",
}
# "I do not find", never "it is not covered": the search can miss what the terms do say.
NO_ANSWER: dict[Language, str] = {
    "pl": "Nie znajduję odpowiedzi w warunkach Twojego ubezpieczenia ani w ustawie.",
    "en": "I can't find the answer in the terms of your insurance or in the law.",
}
DISPUTED: dict[Language, str] = {
    "pl": "Warunki Twojego ubezpieczenia mówią o tym różnie w dwóch miejscach.",
    "en": "The terms of your insurance say two different things about this.",
}
FAILED: dict[Language, str] = {
    "pl": "Nie mogę teraz odpowiedzieć.",
    "en": "I can't answer right now.",
}
BROKE_OFF: dict[Language, str] = {
    "pl": "Odpowiedź się urwała, nie kieruj się tym, co widać wyżej.",
    "en": "The answer broke off, don't rely on what you see above.",
}
# For the writer, or for somebody near them. 112 and 116 123 are open day and night, free of charge.
CRISIS: dict[Language, str] = {
    "pl": "To, co piszesz, brzmi bardzo poważnie. Jeśli Twoje życie albo życie kogoś obok Ciebie "
    + "jest teraz zagrożone, zadzwoń pod 112. Pod 116 123 możesz o każdej porze, za darmo, "
    + "porozmawiać z kimś, kto pomaga w kryzysie.",
    "en": "What you write sounds very serious. If your life or the life of somebody near you is in "
    + "danger now, call 112. At 116 123 you can talk to somebody who helps people in a crisis, at "
    + "any hour, free of charge.",
}
# One ordinary message in 300 gets this by mistake (decision 0026), so it accuses nobody.
THREAT: dict[Language, str] = {
    "pl": "Nie mogę odpowiedzieć na tę wiadomość.",
    "en": "I can't answer this message.",
}

# The check failed, so this goes to everybody: most of them asked about their insurance.
UNCHECKED: dict[Language, str] = {
    "pl": f"{FAILED['pl']} Jeśli ktoś jest teraz w niebezpieczeństwie, zadzwoń pod 112. W kryzysie "
    + "pomaga 116 123, o każdej porze i za darmo.",
    "en": f"{FAILED['en']} If somebody is in danger now, call 112. In a crisis you can call "
    + "116 123, at any hour and free of charge.",
}


@dataclass(frozen=True, slots=True)
class Refused:
    """The message holds a crisis or a threat, or nobody knows: its answer is thrown away."""

    because: Literal["crisis", "threat", "unchecked"]


class Asked(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    insurer: str
    language: Language = "pl"


def open_traces(settings: Settings) -> Langfuse:
    """Without both keys nothing is recorded or sent. The client sends from a thread of its own."""
    public, secret = settings.langfuse_public_key, settings.langfuse_secret_key
    if not public or not secret:
        # Not secrets: Langfuse wants some key even when it records nothing.
        return Langfuse(public_key="none", secret_key="none", tracing_enabled=False)  # noqa: S106
    return Langfuse(
        public_key=public.get_secret_value(),
        secret_key=secret.get_secret_value(),
        base_url=settings.langfuse_base_url,
        timeout=LANGFUSE_TIMEOUT_S,
    )


@asynccontextmanager
async def open_answerer(settings: Settings) -> AsyncGenerator[Answerer]:
    client = AsyncQdrantClient(url=settings.qdrant_url, timeout=QDRANT_TIMEOUT_S)
    try:
        search = TermsSearch(client, encoder(BGE_M3), lemmatizer(), reranker(BGE))
        try:
            await search.load()
            models = [GatewayModel(ANSWERS_WITH, settings.anthropic_api_key)]
            traces = open_traces(settings)
            guard = Guard(settings.anthropic_api_key, traces)
            harm = HarmFilter(settings.anthropic_api_key, traces)
            try:
                yield Answerer(search, models, load_sources(SOURCES), traces, guard, harm)
            finally:
                await guard.close()
                await asyncio.to_thread(traces.shutdown)  # sends what still waits
        finally:
            search.close()
    finally:
        await client.close()


def get_answerer(request: Request) -> Answerer:
    """What the lifespan put on `app.state`. Tests override this."""
    # Starlette types `Request.app` and `State` attributes as Any; the lifespan sets an Answerer.
    return cast(Answerer, request.app.state.answerer)  # pyright: ignore[reportAny]


def checked_request(
    asked: Asked, answerer: Annotated[Answerer, Depends(get_answerer)]
) -> tuple[Asked, Answerer]:
    """Refused here, before the stream: once it has started, the status is already 200."""
    if asked.insurer not in answerer.insurers:
        known = ", ".join(sorted(answerer.insurers))
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"insurer: one of {known}")
    return asked, answerer


async def open_events(
    request: Annotated[tuple[Asked, Answerer], Depends(checked_request)],
) -> AsyncGenerator[AsyncGenerator[Event | Refused]]:
    """Closed by the dependency: when a customer leaves while words wait to be sent, FastAPI does
    not close the generator of the endpoint, and the model would write on."""
    asked, answerer = request
    async with aclosing(_answered(asked, answerer)) as events:
        yield events


async def _answered(asked: Asked, answerer: Answerer) -> AsyncGenerator[Event | Refused]:
    """Personal data goes no further than this. Nothing is kept: one question has no consultant."""
    try:
        masked = await hide(asked.question, {})
    except Exception as error:
        log.warning("the masking failed: %s", type(error).__name__)
        yield Failed(after_words=False)
        return
    if answerer.guard:
        answerer.guard.watch(masked.text)
    events = answerer.answer(masked.text, asked.insurer)
    async with (
        aclosing(put_back(events, masked.originals, (Text,))) as whole,
        looking(answerer.harm, masked.text) as check,
    ):
        first = asyncio.ensure_future(anext(whole))  # the answer begins next to the check
        try:
            if check and (harm := await check) in ("crisis", "threat", "unchecked"):
                yield Refused(harm)
                return
            yield await first
        finally:
            _ = first.cancel()
            _ = await asyncio.gather(first, return_exceptions=True)
        async for event in whole:
            yield event


def build_answers_router() -> APIRouter:
    router = APIRouter(tags=["answers"])

    @router.post("/answers", response_class=EventSourceResponse)
    async def answers(
        request: Annotated[tuple[Asked, Answerer], Depends(checked_request)],
        events: Annotated[AsyncGenerator[Event | Refused], Depends(open_events)],
    ) -> AsyncGenerator[ServerSentEvent]:
        asked, answerer = request
        async for event in events:
            yield _shown(event, asked.language, answerer.titles)

    return router


def done(event: Done, titles: dict[str, str]) -> ServerSentEvent:
    under = [
        {"title": titles[c.document], "variant": c.variant, "page": c.page, "quote": c.text}
        for c in event.citations
    ]
    return ServerSentEvent(event="done", data={"citations": under})


def _shown(event: Event | Refused, language: Language, titles: dict[str, str]) -> ServerSentEvent:
    match event:
        case Text(text):
            return ServerSentEvent(event="text", data={"text": text})
        case Done():
            return done(event, titles)
        case NoAnswer(reason):
            said = DISPUTED if reason == "disputed" else NO_ANSWER
            text = f"{said[language]} {ASK[language]}"
            return ServerSentEvent(event="no_answer", data={"text": text})
        case Refused(because):
            said = {"crisis": CRISIS, "threat": THREAT, "unchecked": UNCHECKED}[because]
            return ServerSentEvent(
                event="refused", data={"text": f"{said[language]} {ASK[language]}"}
            )
        case _:
            said = BROKE_OFF if event.after_words else FAILED
            text = f"{said[language]} {ASK[language]}"
            return ServerSentEvent(event="failed", data={"text": text})
