"""One message of a customer, from the lock on the conversation to the last event."""

import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, aclosing, asynccontextmanager
from dataclasses import replace
from datetime import date
from typing import Protocol, cast

from langchain_core.runnables import RunnableConfig
from langfuse import Langfuse, propagate_attributes
from langgraph.types import Command, StateSnapshot

from konsultant_ai.agent.events import (
    AgentEvent,
    Crisis,
    HandedOff,
    Offered,
    Opened,
    Said,
    ToConfirm,
)
from konsultant_ai.agent.graph import Graph, build
from konsultant_ai.agent.handoff import HandOff
from konsultant_ai.agent.state import Answer, SavedClaim, State, Turn, first_state, is_yes
from konsultant_ai.agent.steps import STORE_S, Answers, Records, StepModel, Steps, facts
from konsultant_ai.agent.store import Claim, Conversation, Language, Store, open_pool, open_saver
from konsultant_ai.answering.answer import Text
from konsultant_ai.answering.guard import Watch
from konsultant_ai.answering.harm import Looks, Verdict
from konsultant_ai.guardrails.personal import Masked, hide, put_back, shown

log = logging.getLogger(__name__)

# After these the customer has the whole answer, and a failure behind it is only in the log.
LAST = {event.__name__ for event in (HandedOff, Offered, Opened, ToConfirm)}
CONNECTIONS = 10
MASKED_S = 5  # to hide personal data, with the reads and writes of the originals
AT_ONCE = 20  # messages being answered, each with a connection that holds its lock


class Conversations(Protocol):
    """`Store`, or the memory of a test."""

    async def start(self, insurer: str, language: Language) -> uuid.UUID: ...

    def turn(self, conversation: uuid.UUID) -> AbstractAsyncContextManager[Conversation]: ...

    async def claim_was_sent(self, conversation: Conversation) -> None: ...

    async def take_sent_claim(self, conversation: Conversation) -> bool: ...

    async def originals(self, conversation: Conversation) -> dict[str, str]: ...

    async def keep_originals(
        self, conversation: Conversation, originals: dict[str, str]
    ) -> None: ...

    async def hand_off(self, conversation: Conversation, hand_off: HandOff) -> None: ...


class HandedOffError(Exception):
    """A person answers this conversation now."""


class NothingToConfirmError(Exception):
    """The customer pressed a button that is no longer there."""


class Agent:
    def __init__(
        self,
        graph: Graph,
        store: Conversations,
        traces: Langfuse,
        insurers: set[str],
        today: Callable[[], date] = date.today,
        guard: Watch | None = None,
        harm: Looks | None = None,
    ) -> None:
        self._guard: Watch | None = guard
        self._harm: Looks | None = harm
        self._running: set[asyncio.Task[None]] = set()  # asyncio itself does not hold them
        self.insurers: set[str] = insurers
        self._graph: Graph = graph
        self._store: Conversations = store
        self._traces: Langfuse = traces
        self._today: Callable[[], date] = today

    async def start(self, insurer: str, language: Language) -> uuid.UUID:
        return await self._store.start(insurer, language)

    @asynccontextmanager
    async def turn(
        self, conversation: uuid.UUID, said: str | bool
    ) -> AsyncGenerator[tuple[Conversation, AsyncGenerator[AgentEvent]]]:
        """The events of the answer to a message, or to a button (True is the yes). Everything that
        can be refused is refused on the way in, before the first event. The conversation is locked
        until the way out."""
        config = RunnableConfig(configurable={"thread_id": str(conversation)})
        async with self._store.turn(conversation) as found:
            if found.handed_off == "crisis":  # a refusal would be all that they read
                yield found, _numbers_again()
                return
            if found.handed_off:
                raise HandedOffError
            if isinstance(said, bool):
                words, originals = said, await self._store.originals(found)
            else:
                masked = await self._masked(said, found)
                words, originals = (masked.text, masked.originals) if masked else (None, {})
            saved = await self._graph.aget_state(config)
            given = await self._given(words, found, saved)
            if self._guard and isinstance(words, str):
                self._guard.watch(words, conversation)
            harm = None
            if self._harm and isinstance(words, str) and not is_yes(words):  # a yes holds no harm
                harm = asyncio.create_task(self._harm.look(words, conversation))
            try:
                events = self._events(given, config, found, words, harm)
                async with aclosing(_with_numbers(events, originals)) as events:
                    yield found, events
            finally:
                if harm:
                    before = _begun(saved) or first_state(None)
                    after = asyncio.create_task(self._no_crisis_alone(harm, found, before))
                    self._running.add(after)
                    after.add_done_callback(self._running.discard)

    async def _given(
        self, words: str | bool | None, conversation: Conversation, saved: StateSnapshot
    ) -> State | Command[object] | None:
        """What the graph goes on with."""
        if saved.interrupts:
            yes = words is True or (isinstance(words, str) and is_yes(words))
            other = words if isinstance(words, str) and not yes else None
            if not await self._store.take_sent_claim(conversation) and yes:
                return None  # a yes to something else: the claim is shown again
            return Command(resume=Answer(yes=yes, said=other))
        if isinstance(words, bool):
            raise NothingToConfirmError
        if _begun(saved):
            return cast(State, cast(object, {"said": words}))
        return first_state(words)

    async def close(self) -> None:
        """The checks of customers who have left. Each has a deadline, so this does too."""
        _ = await asyncio.gather(*self._running)

    async def _no_crisis_alone(
        self, harm: asyncio.Task[Verdict], conversation: Conversation, before: State
    ) -> None:
        """After the turn, which hands a crisis over unless the customer left or a save broke. When
        the turn has done it, this changes nothing."""
        if await harm != "crisis":
            return
        try:
            async with asyncio.timeout(STORE_S):
                await self._store.hand_off(conversation, facts(before, "crisis"))
        except Exception as error:
            log.warning(
                "a crisis without a consultant, conversation %s: %s",
                conversation.id,
                type(error).__name__,
            )

    async def _masked(self, said: str, conversation: Conversation) -> Masked | None:
        """Before anything reads the message. None: it failed, so nobody may read it."""
        try:
            async with asyncio.timeout(MASKED_S):
                before = await self._store.originals(conversation)
                masked = await hide(said, before)
                if new := {k: v for k, v in masked.originals.items() if k not in before}:
                    await self._store.keep_originals(conversation, new)
                return masked
        except Exception as error:
            log.warning("the masking failed: %s", type(error).__name__)
            return None

    async def _events(
        self,
        given: State | Command[object] | None,
        config: RunnableConfig,
        conversation: Conversation,
        said: str | bool | None,
        harm: asyncio.Task[Verdict] | None,
    ) -> AsyncGenerator[AgentEvent]:
        with propagate_attributes(session_id=str(conversation.id)):
            trace = self._traces.start_observation(name="turn", as_type="agent", input=said)
        seen: list[str] = []
        turn = Turn(conversation, self._today(), trace, unread=said is None, harm=harm)
        try:
            async with aclosing(self._run(given, config, turn)) as events:
                async for event in events:
                    if not seen or seen[-1] != type(event).__name__:
                        seen.append(type(event).__name__)
                    yield event
        except Exception as error:  # Postgres, or a fault of ours: the customer is not left alone
            log.warning("a turn failed: %s", type(error).__name__)
            _ = trace.update(level="ERROR", status_message=type(error).__name__)
            verdict = await asyncio.shield(harm) if harm else "none"
            if verdict == "crisis" and Crisis.__name__ not in seen:
                seen.append(Crisis.__name__)
                yield Crisis()
            if not seen or seen[-1] not in LAST:
                unchecked = turn.unread or verdict == "unchecked"
                yield Offered("unchecked" if unchecked else "failed")
        finally:
            _ = trace.update(output=seen)
            _ = trace.end()

    async def _run(
        self,
        given: State | Command[object] | None,
        config: RunnableConfig,
        turn: Turn,
    ) -> AsyncGenerator[AgentEvent]:
        if given is not None:
            run = self._graph.astream(  # pyright: ignore[reportUnknownMemberType]
                given,
                config,
                context=turn,
                stream_mode="custom",
                durability="sync",
            )
            async with aclosing(cast(AsyncGenerator[AgentEvent], run)) as events:
                async for event in events:
                    yield event
        waiting = (await self._graph.aget_state(config)).interrupts
        if waiting:
            claim = cast(SavedClaim, waiting[0].value)
            day = date.fromisoformat(claim["event_date"])
            yield ToConfirm(Claim(claim["policy_number"], day, claim["description"]))
            await self._store.claim_was_sent(turn.conversation)


def _begun(saved: StateSnapshot) -> State | None:
    """None also when the first turn broke before its first step. LangGraph shows what that turn
    was given as if it was saved, and throws it away when the next one comes."""
    return cast(State, cast(object, saved.values)) if saved.values.get("heard") else None


async def _numbers_again() -> AsyncGenerator[AgentEvent]:
    yield Crisis()
    yield HandedOff("crisis")


async def _with_numbers(
    events: AsyncGenerator[AgentEvent], originals: dict[str, str]
) -> AsyncGenerator[AgentEvent]:
    """The customer reads their own numbers, not the placeholders that the model wrote."""
    async with aclosing(put_back(events, originals, (Said, Text))) as whole:
        async for event in whole:
            if isinstance(event, ToConfirm):
                words = shown(event.claim.description, originals)
                yield ToConfirm(replace(event.claim, description=words))
            else:
                yield event


@asynccontextmanager
async def open_agent(
    dsn: str,
    model: StepModel,
    answers: Answers,
    insurers: set[str],
    traces: Langfuse,
    today: Callable[[], date] = date.today,
    records: Callable[[Store], Records] = lambda store: store,
    guard: Watch | None = None,
    harm: Looks | None = None,
) -> AsyncGenerator[Agent]:
    """Does not wait for Postgres: the readiness probe says when it is not there. `records` puts
    something between the agent and the store, such as a policy system that does not answer."""
    async with open_pool(dsn, CONNECTIONS) as pool, open_pool(dsn, AT_ONCE) as turns:
        store = Store(pool, turns)
        graph = build(Steps(model, answers, records(store)), open_saver(pool))
        agent = Agent(graph, store, traces, insurers, today, guard, harm)
        try:
            yield agent
        finally:
            await agent.close()
