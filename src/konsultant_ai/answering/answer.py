"""One question, from the search to the last word of the answer.

A model can be replaced as long as the customer has seen nothing. The first words come after the
numbers of the sentences, so that is later than the first piece of the reply, and the fallback of
LiteLLM ends there (decision 0019).
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Generator, Mapping, Sequence
from contextlib import aclosing, contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from langfuse import Langfuse, LangfuseGeneration, LangfuseRetriever, LangfuseSpan

from konsultant_ai.answering.breaker import Breaker
from konsultant_ai.answering.gateway import Call
from konsultant_ai.answering.guard import Watch
from konsultant_ai.answering.harm import Looks
from konsultant_ai.answering.prompt import Message, messages
from konsultant_ai.answering.reply import CheckedReply, Citation, NoAnswerError
from konsultant_ai.corpus.sources import Source, documents_for, insurers
from konsultant_ai.retrieval.chunking import Chunk

log = logging.getLogger(__name__)

SEARCH_S = 10
PAUSE_S = 10  # between two pieces, once the customer reads


class Search(Protocol):
    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]: ...


class Model(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def first_words_s(self) -> float: ...

    def reply(self, messages: Sequence[Message], call: Call) -> AsyncGenerator[str]: ...


@dataclass(frozen=True, slots=True)
class Text:
    text: str


@dataclass(frozen=True, slots=True)
class Done:
    citations: list[Citation]


@dataclass(frozen=True, slots=True)
class NoAnswer:
    """The passages do not say, or the terms say two different things."""

    reason: Literal["not_in_terms", "disputed"]


@dataclass(frozen=True, slots=True)
class Failed:
    after_words: bool  # the customer already reads the beginning of an answer


type Event = Text | Done | NoAnswer | Failed


async def answer(
    question: str,
    documents: set[str],
    search: Search,
    models: Sequence[tuple[Model, Breaker]],
    sources: Mapping[str, Source],
    trace: LangfuseSpan,
) -> AsyncGenerator[Event]:
    """The models in the order in which they are asked: the next one only when the one before it
    failed and showed nothing, or keeps failing and is left alone for a while."""
    try:
        passages = await _found(question, documents, search, trace)
    except Exception:  # Qdrant or a model of the search: the customer hears it either way
        yield Failed(after_words=False)
        return
    sent = messages(question, passages, {name: source.title for name, source in sources.items()})
    for model, breaker in models:
        if not breaker.lets_through():
            continue
        checked = CheckedReply(passages, sources)
        try:
            async with aclosing(_words(model, sent, checked, trace)) as words:
                async for text in words:
                    yield Text(text)
            breaker.worked()
            yield Done(checked.citations)
            return
        except NoAnswerError as error:
            breaker.worked()  # the provider is there, whatever the model wrote
            if error.reason != "broken":
                yield NoAnswer(error.reason)
                return
        except Exception:  # whatever broke is in the log and in the trace
            breaker.failed()
        if checked.answer:
            yield Failed(after_words=True)
            return
    yield Failed(after_words=False)


class Answerer:
    """What the endpoint needs: the search, the models and the documents of every insurer. Each
    question leaves one trace: what was found, what each model wrote and what the customer got."""

    def __init__(
        self,
        search: Search,
        models: Sequence[Model],
        sources: list[Source],
        traces: Langfuse,
        guard: Watch | None = None,
        harm: Looks | None = None,
    ) -> None:
        # The two filters read what customers write; the endpoints ask them.
        self.guard: Watch | None = guard
        self.harm: Looks | None = harm
        self.titles: dict[str, str] = {source.id: source.title for source in sources}
        self.insurers: set[str] = insurers(sources)
        self._search: Search = search
        self._models: list[tuple[Model, Breaker]] = [
            (model, Breaker(trial_s=model.first_words_s)) for model in models
        ]
        self._sources: dict[str, Source] = {source.id: source for source in sources}
        self.traces: Langfuse = traces

    async def answer(self, question: str, insurer: str) -> AsyncGenerator[Event]:
        documents = documents_for(insurer, list(self._sources.values()))
        asked = {"question": question, "insurer": insurer}
        trace = self.traces.start_observation(name="answer", as_type="span", input=asked)
        words, ending = "", "the customer left"
        citations: list[Citation] = []
        try:
            events = answer(question, documents, self._search, self._models, self._sources, trace)
            async with aclosing(events):
                async for event in events:
                    match event:
                        case Text(text):
                            words += text
                        case Done(citations):
                            ending = "answered"
                        case NoAnswer(reason):
                            ending = reason
                        case Failed():
                            ending = "failed"
                    yield event
        finally:
            quoted = [asdict(citation) for citation in citations]
            _ = trace.update(output={"ending": ending, "answer": words, "citations": quoted})
            _ = trace.end()


async def _found(
    question: str, documents: set[str], search: Search, trace: LangfuseSpan
) -> list[Chunk]:
    step = trace.start_observation(name="search", as_type="retriever", input=question)
    with _recorded(step, "the search"):
        async with asyncio.timeout(SEARCH_S):
            passages = await search.chunks(question, documents)
        _ = step.update(output=[asdict(passage) for passage in passages])
        return passages


async def _words(
    model: Model, sent: Sequence[Message], checked: CheckedReply, trace: LangfuseSpan
) -> AsyncGenerator[str]:
    """The new words of the answer, each in time."""
    call = Call()
    step = trace.start_observation(
        name="reply", as_type="generation", model=model.name, input=list(sent)
    )
    loop = asyncio.get_running_loop()
    deadline = loop.time() + model.first_words_s
    pieces = model.reply(sent, call)
    with _recorded(step, model.name):
        try:
            async with aclosing(pieces):
                while True:
                    async with asyncio.timeout_at(deadline):
                        piece = await anext(pieces, None)
                    if piece is None:
                        checked.end()
                        return
                    if new := checked.add(piece):
                        if new == checked.answer:
                            _ = step.update(completion_start_time=datetime.now(UTC))
                        yield new
                    if checked.answer:
                        deadline = loop.time() + PAUSE_S
        finally:
            _ = step.update(output=checked.raw)
            if call.tokens_in:  # known only when the stream was read to its end
                _ = step.update(
                    usage_details={"input": call.tokens_in, "output": call.tokens_out},
                    cost_details={"total": call.usd},
                )


@contextmanager
def _recorded(step: LangfuseRetriever | LangfuseGeneration, name: str) -> Generator[None]:
    """Ends the step whatever happens in it; a failure is named in the log and in the trace, by its
    type alone: a message can hold the words of a customer or a key."""
    try:
        yield
    except NoAnswerError as error:
        _ = step.update(level="WARNING", status_message=error.reason)
        raise
    except Exception as error:
        log.warning("%s failed: %s", name, type(error).__name__)
        _ = step.update(level="ERROR", status_message=type(error).__name__)
        raise
    finally:
        _ = step.end()
