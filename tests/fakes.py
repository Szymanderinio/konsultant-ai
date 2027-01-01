"""Parts of the app that tests use in the place of the real ones."""

import asyncio
import copy
import json
import uuid
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date

from langfuse import Langfuse
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from psycopg import OperationalError
from psycopg_pool import PoolTimeout

from konsultant_ai.agent.handoff import HandOff
from konsultant_ai.agent.policies import Policy
from konsultant_ai.agent.store import (
    BusyError,
    Claim,
    Conversation,
    Language,
    UnknownConversationError,
)
from konsultant_ai.agent.tools import Sent
from konsultant_ai.answering.answer import Answerer, Done, Event, NoAnswer, Text
from konsultant_ai.answering.gateway import Step
from konsultant_ai.answering.reply import Citation
from konsultant_ai.config import Settings
from konsultant_ai.retrieval.chunking import Chunk


class NoSearch:
    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        raise AssertionError((question, documents))


class Traces:
    """The real Langfuse client, with the memory of the test in the place of the network."""

    def __init__(self) -> None:
        self._sent: InMemorySpanExporter = InMemorySpanExporter()
        # A key of its own: Langfuse keeps one client per public key.
        self.client: Langfuse = Langfuse(
            public_key=uuid.uuid4().hex, secret_key=uuid.uuid4().hex, span_exporter=self._sent
        )

    def steps(self) -> dict[str, dict[str, object]]:
        """What Langfuse would get, by the name of the step, in the order of their ends."""
        self.client.flush()
        return {span.name: dict(span.attributes or {}) for span in self._sent.get_finished_spans()}

    def tree(self) -> set[tuple[str, str | None]]:
        """Each step with the one it is under."""
        self.client.flush()
        spans = self._sent.get_finished_spans()
        names = {span.context.span_id: span.name for span in spans if span.context}
        return {(s.name, names[s.parent.span_id] if s.parent else None) for s in spans}


# Not secrets: Langfuse wants some key even when it records nothing.
NO_TRACES = Langfuse(public_key="none", secret_key="none", tracing_enabled=False)  # noqa: S106


@asynccontextmanager
async def no_answerer(_settings: Settings) -> AsyncGenerator[Answerer]:
    """The app without the models of the search, which CI does not install."""
    yield Answerer(NoSearch(), [], [], NO_TRACES)


TODAY = date(2026, 12, 29)
POLICY = Policy(
    number="PL-123456",
    insurer="PZU",
    covers="OC, AC",
    car="Fiat 126p 1990",
    valid_from=date(2026, 1, 1),
    valid_to=date(2026, 12, 31),
)
CLAIM = {"policy_number": POLICY.number, "event_date": "2026-12-28", "description": "Rysa."}
QUOTE = Citation("pzu-auto", "", 3, "Masz 7 dni na zgłoszenie szkody.")
ANSWER: list[Event] = [Text("Masz "), Text("7 dni."), Done([QUOTE])]
NOTHING_FOUND: list[Event] = [NoAnswer("not_in_terms")]


def says(words: str) -> Sent:
    return {"role": "assistant", "content": words}


def calls(*asked: tuple[str, Mapping[str, object]], words: str | None = None) -> Sent:
    """A reply with tools, in the shape in which LiteLLM gave it on 2026-12-29."""
    tools = [
        {
            "id": f"toolu_{uuid.uuid4().hex}",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
        }
        for name, arguments in asked
    ]
    reply: Sent = {"role": "assistant", "tool_calls": tools}
    return {**reply, "content": words} if words else reply


def searches(question: str = "Ile mam dni?") -> Sent:
    return calls(("search_terms", {"question": question}))


def hands_off(reason: str) -> Sent:
    texts = {"customer_wants": "rozmowa", "summary": "Klient pyta o szkodę."}
    return calls(("hand_off", {"reason": reason, **texts}))


@dataclass
class Scripted:
    """The model of the agent: gives the replies one by one and keeps what it was sent."""

    replies: list[Sent | Exception]
    tokens: int = 100
    name: str = "test/model"
    first_words_s: float = 1.0
    stop: str = "stop"
    hangs: bool = False  # after the words
    usd: float = 0.0
    closed: int = 0
    asked: list[list[Mapping[str, object]]] = field(
        default_factory=list[list[Mapping[str, object]]]
    )
    tools: list[Sequence[Mapping[str, object]]] = field(
        default_factory=list[Sequence[Mapping[str, object]]]
    )

    async def step(
        self,
        messages: Sequence[Mapping[str, object]],
        tools: Sequence[Mapping[str, object]],
        step: Step,
    ) -> AsyncGenerator[str]:
        self.asked.append(copy.deepcopy(list(messages)))
        self.tools.append(copy.deepcopy(tools))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        try:
            if isinstance(words := reply.get("content"), str):
                yield words
            if self.hangs:
                await asyncio.Event().wait()
        finally:
            self.closed += 1
        step.message = reply
        step.tokens_in, step.tokens_out, step.stop = self.tokens, 0, self.stop
        step.usd = self.usd


@dataclass
class Answered:
    """The answer step of M4: each question gets the next list of events."""

    events: list[list[Event]]
    asked: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    async def answer(self, question: str, insurer: str) -> AsyncGenerator[Event]:
        self.asked.append((question, insurer))
        for event in self.events.pop(0):
            yield event


class Memory:
    """The tables of `Store`, with the same rules, in the place of Postgres."""

    def __init__(self) -> None:
        self.conversations: dict[uuid.UUID, tuple[str, Language]] = {}
        self.busy: set[uuid.UUID] = set()
        self.claims: dict[tuple[str, date], Claim] = {}
        self.hand_offs: dict[uuid.UUID, HandOff] = {}
        self.shown: set[uuid.UUID] = set()
        self.kept: dict[uuid.UUID, dict[str, str]] = {}
        self.broken: set[str] = set()  # the methods that raise
        self.slow: set[str] = set()  # the methods that never end
        self.full: bool = False  # no free connection

    async def _works(self, name: str) -> None:
        if name in self.slow:
            await asyncio.Event().wait()
        if name in self.broken:
            raise OperationalError(name)

    async def policy(self, number: str, insurer: str) -> Policy | None:
        await self._works("policy")
        return POLICY if (number, insurer) == (POLICY.number, POLICY.insurer) else None

    async def open_claim(self, claim: Claim, conversation: Conversation) -> tuple[str, bool]:
        await self._works("open_claim")
        assert conversation.id in self.conversations
        day = (claim.policy_number, claim.event_date)
        new = day not in self.claims
        self.claims.setdefault(day, claim)
        return f"SZK-{list(self.claims).index(day) + 1:06}", new

    async def hand_off(self, conversation: Conversation, hand_off: HandOff) -> None:
        await self._works("hand_off")
        first = self.hand_offs.setdefault(conversation.id, hand_off)
        texts = {"customer_wants": hand_off.customer_wants, "summary": hand_off.summary}
        written = {name: text for name, text in texts.items() if text}
        if hand_off.reason == "crisis":
            written["reason"] = "crisis"
        self.hand_offs[conversation.id] = first.model_copy(update=written)

    async def originals(self, conversation: Conversation) -> dict[str, str]:
        await self._works("originals")
        return dict(self.kept.get(conversation.id, {}))

    async def keep_originals(self, conversation: Conversation, originals: dict[str, str]) -> None:
        await self._works("keep_originals")
        self.kept.setdefault(conversation.id, {}).update(originals)

    async def claim_was_sent(self, conversation: Conversation) -> None:
        await self._works("claim_was_sent")
        self.shown.add(conversation.id)

    async def take_sent_claim(self, conversation: Conversation) -> bool:
        await self._works("take_sent_claim")
        was = conversation.id in self.shown
        self.shown.discard(conversation.id)
        return was

    async def start(self, insurer: str, language: Language) -> uuid.UUID:
        if self.full:
            raise PoolTimeout
        await self._works("start")
        conversation = uuid.uuid4()
        self.conversations[conversation] = (insurer, language)
        return conversation

    @asynccontextmanager
    async def turn(self, conversation: uuid.UUID) -> AsyncGenerator[Conversation]:
        if conversation not in self.conversations:
            raise UnknownConversationError
        if conversation in self.busy:
            raise BusyError
        self.busy.add(conversation)
        try:
            over = found.reason if (found := self.hand_offs.get(conversation)) else None
            yield Conversation(conversation, *self.conversations[conversation], over)
            await self._works("end of turn")
        finally:
            self.busy.remove(conversation)
