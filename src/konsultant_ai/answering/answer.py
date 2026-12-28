"""One question, from the search to the last word of the answer.

A model can be replaced as long as the customer has seen nothing. The first words come after the
quotes, so that is later than the first piece of the reply: a fallback inside LiteLLM would end
there (decision 0019).
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Literal, Protocol

from konsultant_ai.answering.prompt import Message, messages
from konsultant_ai.answering.reply import CheckedReply, Citation, NoAnswerError
from konsultant_ai.corpus.sources import Source, documents_for, insurers
from konsultant_ai.retrieval.chunking import Chunk

log = logging.getLogger(__name__)

SEARCH_S = 10
FIRST_WORDS_S = 20
PAUSE_S = 10  # between two pieces, once the customer reads

type Write = Callable[[Sequence[Message]], AsyncGenerator[str]]  # one answering model


class Search(Protocol):
    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]: ...


@dataclass(frozen=True, slots=True)
class Text:
    text: str


@dataclass(frozen=True, slots=True)
class Done:
    citations: list[Citation]


@dataclass(frozen=True, slots=True)
class NoAnswer:
    reason: Literal["not_in_terms", "false_quote"]


@dataclass(frozen=True, slots=True)
class Failed:
    after_words: bool  # the customer already reads the beginning of an answer


type Event = Text | Done | NoAnswer | Failed


async def answer(
    question: str,
    documents: set[str],
    search: Search,
    models: Sequence[Write],
    titles: Mapping[str, str],
) -> AsyncGenerator[Event]:
    """The models in the order in which they are asked: the next one only when the one before it
    failed and showed nothing."""
    try:
        async with asyncio.timeout(SEARCH_S):
            passages = await search.chunks(question, documents)
    except Exception as error:  # Qdrant or a model of the search: the customer hears it either way
        log.warning("the search failed: %s", type(error).__name__)
        yield Failed(after_words=False)
        return
    sent = messages(question, passages, titles)
    for write in models:
        checked = CheckedReply(passages)
        try:
            async with aclosing(_words(write(sent), checked)) as words:
                async for text in words:
                    yield Text(text)
            yield Done(checked.citations)
            return
        except NoAnswerError as error:
            if error.reason != "broken":
                yield NoAnswer(error.reason)
                return
            log.warning("the reply of an answering model is broken")
        except Exception as error:  # whatever broke, the next model may work
            log.warning("an answering model failed: %s", type(error).__name__)
        if checked.answer:
            yield Failed(after_words=True)
            return
    yield Failed(after_words=False)


class Answerer:
    """What the endpoint needs: the search, the models and the documents of every insurer."""

    def __init__(self, search: Search, models: Sequence[Write], sources: list[Source]) -> None:
        self.titles: dict[str, str] = {source.id: source.title for source in sources}
        self.insurers: set[str] = insurers(sources)
        self._search: Search = search
        self._models: Sequence[Write] = models
        self._sources: list[Source] = sources

    def answer(self, question: str, insurer: str) -> AsyncGenerator[Event]:
        documents = documents_for(insurer, self._sources)
        return answer(question, documents, self._search, self._models, self.titles)


async def _words(pieces: AsyncGenerator[str], checked: CheckedReply) -> AsyncGenerator[str]:
    """The new words of the answer, each in time."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + FIRST_WORDS_S
    async with aclosing(pieces):
        while True:
            async with asyncio.timeout_at(deadline):
                piece = await anext(pieces, None)
            if piece is None:
                checked.end()
                return
            if new := checked.add(piece):
                yield new
            if checked.answer:
                deadline = loop.time() + PAUSE_S
