"""Parts of the app that tests use in the place of the real ones."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from konsultant_ai.answering.answer import Answerer
from konsultant_ai.config import Settings
from konsultant_ai.retrieval.chunking import Chunk


class NoSearch:
    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        raise AssertionError((question, documents))


@asynccontextmanager
async def no_answerer(_settings: Settings) -> AsyncGenerator[Answerer]:
    """The app without the models of the search, which CI does not install."""
    yield Answerer(NoSearch(), [], [])
