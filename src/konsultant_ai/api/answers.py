"""`POST /answers`: one question of a customer, the answer over SSE.

Events: `text` (the next words), then `done` with what to show under the answer; or `no_answer` or
`failed`, each with the sentence that the customer reads.
"""

from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, Field
from qdrant_client import AsyncQdrantClient

from konsultant_ai.answering.answer import Answerer, Done, Event, NoAnswer, Text
from konsultant_ai.answering.gateway import BIELIK, HAIKU, writer
from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.retrieval.lemmas import lemmatizer
from konsultant_ai.retrieval.models import BGE_M3, encoder
from konsultant_ai.retrieval.rerank import BGE, reranker
from konsultant_ai.retrieval.terms import QDRANT_TIMEOUT_S, TermsSearch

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
FAILED: dict[Language, str] = {
    "pl": "Nie mogę teraz odpowiedzieć.",
    "en": "I can't answer right now.",
}
BROKE_OFF: dict[Language, str] = {
    "pl": "Odpowiedź się urwała, nie kieruj się tym, co widać wyżej.",
    "en": "The answer broke off, don't rely on what you see above.",
}


class Asked(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    insurer: str
    language: Language = "pl"


@asynccontextmanager
async def open_answerer(settings: Settings) -> AsyncGenerator[Answerer]:
    client = AsyncQdrantClient(url=settings.qdrant_url, timeout=QDRANT_TIMEOUT_S)
    try:
        search = TermsSearch(client, encoder(BGE_M3), lemmatizer(), reranker(BGE))
        try:
            await search.load()
            models = [writer(HAIKU, settings.anthropic_api_key), writer(BIELIK, None)]
            yield Answerer(search, models, load_sources(SOURCES))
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


def build_answers_router() -> APIRouter:
    router = APIRouter(tags=["answers"])

    @router.post("/answers", response_class=EventSourceResponse)
    async def answers(
        request: Annotated[tuple[Asked, Answerer], Depends(checked_request)],
    ) -> AsyncGenerator[ServerSentEvent]:
        asked, answerer = request
        async with aclosing(answerer.answer(asked.question, asked.insurer)) as events:
            async for event in events:
                yield _shown(event, asked.language, answerer.titles)

    return router


def _shown(event: Event, language: Language, titles: dict[str, str]) -> ServerSentEvent:
    match event:
        case Text(text):
            return ServerSentEvent(event="text", data={"text": text})
        case Done(citations):
            under = [
                {"title": titles[c.document], "variant": c.variant, "page": c.page, "quote": c.text}
                for c in citations
            ]
            return ServerSentEvent(event="done", data={"citations": under})
        case NoAnswer():
            text = f"{NO_ANSWER[language]} {ASK[language]}"
            return ServerSentEvent(event="no_answer", data={"text": text})
        case _:
            said = BROKE_OFF if event.after_words else FAILED
            text = f"{said[language]} {ASK[language]}"
            return ServerSentEvent(event="failed", data={"text": text})
