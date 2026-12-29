"""One message of a customer, from the lock on the conversation to the last event."""

import logging
import uuid
from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, aclosing, asynccontextmanager
from datetime import date
from typing import Protocol, cast

from langchain_core.runnables import RunnableConfig
from langfuse import Langfuse, LangfuseAgent, propagate_attributes
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command

from konsultant_ai.agent.events import AgentEvent, Offered, ToConfirm
from konsultant_ai.agent.graph import Graph, build
from konsultant_ai.agent.state import Answer, SavedClaim, State, Turn, first_state
from konsultant_ai.agent.steps import Answers, Records, StepModel, Steps
from konsultant_ai.agent.store import Claim, Conversation, Language, Store, open_pool

log = logging.getLogger(__name__)

YES = {"tak", "yes"}
CONNECTIONS = 10
AT_ONCE = 20  # messages being answered, each with a connection that holds its lock


class Conversations(Protocol):
    """`Store`, or the memory of a test."""

    async def start(self, insurer: str, language: Language) -> uuid.UUID: ...

    def turn(self, conversation: uuid.UUID) -> AbstractAsyncContextManager[Conversation]: ...


class HandedOffError(Exception):
    """A person answers this conversation now."""


class NothingToConfirmError(Exception):
    """The customer pressed a button that is no longer there."""


def is_yes(said: str) -> bool:
    """Only the word itself: "tak, ale data jest zła" is not a yes."""
    return said.strip().rstrip(".!").casefold() in YES


class Agent:
    def __init__(
        self,
        graph: Graph,
        store: Conversations,
        traces: Langfuse,
        insurers: set[str],
        today: Callable[[], date] = date.today,
    ) -> None:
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
            if found.handed_off:
                raise HandedOffError
            saved = await self._graph.aget_state(config)
            given: State | Command[object]
            if saved.interrupts:
                yes = said if isinstance(said, bool) else is_yes(said)
                words = said if isinstance(said, str) and not yes else None
                given = Command(resume=Answer(yes=yes, said=words))
            elif isinstance(said, bool):
                raise NothingToConfirmError
            elif saved.values:
                given = cast(State, cast(object, {"said": said}))
            else:
                given = first_state(said)
            async with aclosing(self._events(given, config, found, said)) as events:
                yield found, events

    async def _events(
        self,
        given: State | Command[object],
        config: RunnableConfig,
        conversation: Conversation,
        said: str | bool,
    ) -> AsyncGenerator[AgentEvent]:
        with propagate_attributes(session_id=str(conversation.id)):
            trace = self._traces.start_observation(name="turn", as_type="agent", input=said)
        seen: list[str] = []
        try:
            async with aclosing(self._run(given, config, conversation, trace)) as events:
                async for event in events:
                    if not seen or seen[-1] != type(event).__name__:
                        seen.append(type(event).__name__)
                    yield event
        except Exception as error:  # Postgres, or a fault of ours: the customer is not left alone
            log.warning("a turn failed: %s", type(error).__name__)
            _ = trace.update(level="ERROR", status_message=type(error).__name__)
            yield Offered("failed")
        finally:
            _ = trace.update(output=seen)
            _ = trace.end()

    async def _run(
        self,
        given: State | Command[object],
        config: RunnableConfig,
        conversation: Conversation,
        trace: LangfuseAgent,
    ) -> AsyncGenerator[AgentEvent]:
        run = self._graph.astream(  # pyright: ignore[reportUnknownMemberType]
            given,
            config,
            context=Turn(conversation, self._today(), trace),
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


@asynccontextmanager
async def open_agent(
    dsn: str,
    model: StepModel,
    answers: Answers,
    insurers: set[str],
    traces: Langfuse,
    today: Callable[[], date] = date.today,
    records: Callable[[Store], Records] = lambda store: store,
) -> AsyncGenerator[Agent]:
    """Does not wait for Postgres: the readiness probe says when it is not there. `records` puts
    something between the agent and the store, such as a policy system that does not answer."""
    async with open_pool(dsn, CONNECTIONS) as pool, open_pool(dsn, AT_ONCE) as turns:
        store = Store(pool, turns)
        graph = build(Steps(model, answers, records(store)), AsyncPostgresSaver(pool))
        yield Agent(graph, store, traces, insurers, today)
