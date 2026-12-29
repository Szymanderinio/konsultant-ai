"""The agent against the real Postgres (`make up` first), with scripted replies of the model.

Each test has a schema of its own, so it starts with empty tables and leaves nothing behind.
"""

import asyncio
import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from datetime import date

import httpx
import pytest
from psycopg import AsyncConnection
from psycopg.sql import SQL, Identifier

from konsultant_ai.agent import agent as agent_module
from konsultant_ai.agent.agent import Agent, open_agent
from konsultant_ai.agent.events import AgentEvent, HandedOff, Opened, Said, ToConfirm
from konsultant_ai.agent.policies import Policy
from konsultant_ai.agent.store import Claim, create_tables, in_schema
from konsultant_ai.agent.tools import Sent
from konsultant_ai.answering.answer import Answerer, Event
from konsultant_ai.api.answers import get_answerer
from konsultant_ai.api.app import create_app
from konsultant_ai.api.conversations import get_agent
from konsultant_ai.config import Settings
from tests.fakes import (
    ANSWER,
    CLAIM,
    NO_TRACES,
    NOTHING_FOUND,
    POLICY,
    TODAY,
    Answered,
    NoSearch,
    Scripted,
    calls,
    hands_off,
    says,
    searches,
)

pytestmark = pytest.mark.integration

ASKS = ToConfirm(Claim(POLICY.number, date(2026, 12, 28), "Rysa."))
OPENS = calls(("open_claim", CLAIM))
PAIRS = 20


@pytest.fixture
async def dsn() -> AsyncGenerator[str]:
    schema = f"test_{uuid.uuid4().hex}"
    whole = Settings().postgres_dsn.get_secret_value()
    async with await AsyncConnection.connect(whole, autocommit=True) as connection:
        await connection.execute(SQL("create schema {}").format(Identifier(schema)))
        try:
            own = in_schema(whole, schema)
            await create_tables(own, [POLICY, *pairs_of_policies()])
            yield own
        finally:
            await connection.execute(SQL("drop schema {} cascade").format(Identifier(schema)))


def pairs_of_policies() -> list[Policy]:
    return [POLICY.model_copy(update={"number": f"PL-2000{n:02}"}) for n in range(PAIRS)]


@asynccontextmanager
async def agent_of(
    dsn: str, replies: Sequence[Sent | Exception], events: Sequence[list[Event]] = ()
) -> AsyncGenerator[tuple[Agent, Scripted]]:
    model = Scripted(list(replies))
    answered = Answered([list(found) for found in events])
    async with open_agent(dsn, model, answered, {"PZU"}, NO_TRACES, lambda: TODAY) as agent:
        yield agent, model


async def send(agent: Agent, conversation: uuid.UUID, said: str | bool) -> list[AgentEvent]:
    async with agent.turn(conversation, said) as (_, events):
        return [event async for event in events]


async def rows(dsn: str, query: str) -> list[tuple[object, ...]]:
    async with await AsyncConnection.connect(dsn) as connection:
        return await (await connection.execute(query.encode())).fetchall()


CLAIMS = "select policy_number, event_date, description from claims order by id"


@pytest.mark.parametrize("then", ["nie", "tak, ale data jest zła", False, None])
async def test_without_a_yes_there_is_no_claim(dsn: str, then: str | bool | None) -> None:
    async with agent_of(dsn, [OPENS, says("Co zmienić?")]) as (agent, _):
        conversation = await agent.start("PZU", "pl")
        assert await send(agent, conversation, "Zgłoś szkodę") == [ASKS]
        if then is not None:
            assert await send(agent, conversation, then) == [Said("Co zmienić?")]
    assert await rows(dsn, CLAIMS) == []


async def test_a_restart_between_the_question_and_the_yes(dsn: str) -> None:
    """The second agent has new connections and knows nothing but the id of the conversation."""
    async with agent_of(dsn, [searches(), OPENS], [ANSWER]) as (agent, model):
        conversation = await agent.start("PZU", "pl")
        await send(agent, conversation, "Ile mam dni?")
        assert await send(agent, conversation, "Zgłoś szkodę") == [ASKS]
        before = model.asked[-1]
    async with agent_of(dsn, [says("Proszę.")]) as (agent, model):
        assert await send(agent, conversation, "tak") == [Opened("SZK-000001", new=True)]
        assert await send(agent, conversation, "Dzięki") == [Said("Proszę.")]
        assert model.asked[-1][: len(before)] == before
    assert await rows(dsn, CLAIMS) == [(POLICY.number, date(2026, 12, 28), "Rysa.")]


async def test_a_second_claim_for_the_same_day_gets_the_number_of_the_first(dsn: str) -> None:
    async with agent_of(dsn, [OPENS, OPENS]) as (agent, _):
        for new in (True, False):
            conversation = await agent.start("PZU", "pl")
            assert await send(agent, conversation, "Zgłoś szkodę") == [ASKS]
            assert await send(agent, conversation, "tak") == [Opened("SZK-000001", new=new)]
    assert len(await rows(dsn, CLAIMS)) == 1


def client_of(agent: Agent) -> httpx.AsyncClient:
    app = create_app(Settings())
    app.dependency_overrides[get_agent] = lambda: agent
    app.dependency_overrides[get_answerer] = lambda: Answerer(NoSearch(), [], [], NO_TRACES)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_two_yeses_at_the_same_moment_open_one_claim(dsn: str) -> None:
    replies = [
        calls(("open_claim", {**CLAIM, "policy_number": policy.number}))
        for policy in pairs_of_policies()
    ]
    async with agent_of(dsn, replies) as (agent, _), client_of(agent) as client:
        for _ in range(PAIRS):
            conversation = await agent.start("PZU", "pl")
            await send(agent, conversation, "Zgłoś szkodę")
            url, yes = f"/conversations/{conversation}/messages", {"confirm": True}
            pair = await asyncio.gather(client.post(url, json=yes), client.post(url, json=yes))
            assert sorted(response.status_code for response in pair) == [200, 409]
    assert len(await rows(dsn, CLAIMS)) == PAIRS
    steps = "select count(*) from checkpoint_writes where channel = 'ran'"
    assert await rows(dsn, f"{steps} and task_path like '%open_claim'") == [(PAIRS,)]


async def test_a_yes_that_nobody_waits_for_is_refused(dsn: str) -> None:
    async with agent_of(dsn, [says("Dzień dobry.")]) as (agent, model), client_of(agent) as client:
        yes = {"confirm": True}
        unknown = await client.post(f"/conversations/{uuid.uuid4()}/messages", json=yes)
        assert unknown.status_code == 404
        conversation = await agent.start("PZU", "pl")
        url = f"/conversations/{conversation}/messages"
        assert (await client.post(url, json=yes)).status_code == 409
        assert model.asked == []
        assert (await client.post(url, json={"text": "Cześć"})).status_code == 200
        assert (await client.post(url, json=yes)).status_code == 409
    assert await rows(dsn, CLAIMS) == []


async def test_more_customers_than_connections_all_get_an_answer(
    dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With one pool the turns would hold every connection and wait for one more."""
    monkeypatch.setattr(agent_module, "CONNECTIONS", 1)
    monkeypatch.setattr(agent_module, "AT_ONCE", 4)
    async with agent_of(dsn, [OPENS] * 4) as (agent, _):
        started = [await agent.start("PZU", "pl") for _ in range(4)]
        seen = await asyncio.gather(*(send(agent, one, "Zgłoś szkodę") for one in started))
    assert seen == [[ASKS]] * 4


async def test_a_conversation_without_a_free_connection_is_told_to_try_again(
    dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_module, "AT_ONCE", 1)
    async with agent_of(dsn, [says("Tak?")]) as (agent, _), client_of(agent) as client:
        first, second = [await agent.start("PZU", "pl") for _ in range(2)]
        async with agent.turn(first, "Halo"):
            url = f"/conversations/{second}/messages"
            assert (await client.post(url, json={"text": "Halo"})).status_code == 503


async def test_a_hand_off_has_its_facts_and_then_its_summary(dsn: str) -> None:
    replies = [searches(), searches(), hands_off("out_of_scope")]
    async with agent_of(dsn, replies, [NOTHING_FOUND, NOTHING_FOUND]) as (agent, _):
        conversation = await agent.start("PZU", "pl")
        await send(agent, conversation, "A?")
        seen: list[tuple[object, ...]] = []
        async with agent.turn(conversation, "B?") as (_, events):
            async for event in events:
                if event == HandedOff("no_answer_twice", "not_in_terms"):
                    seen = await rows(dsn, "select reason, summary, tools from hand_offs")
        async with client_of(agent) as client:
            url = f"/conversations/{conversation}/messages"
            assert (await client.post(url, json={"text": "Halo?"})).status_code == 409
    assert seen == [("no_answer_twice", "", ["search_terms", "search_terms"])]
    saved = await rows(dsn, "select reason, summary, customer_wants from hand_offs")
    assert saved == [("no_answer_twice", "Klient pyta o szkodę.", "rozmowa")]


async def test_a_claim_and_a_hand_off_do_not_wait_for_the_lock_of_their_turn(dsn: str) -> None:
    async with agent_of(dsn, [OPENS, hands_off("customer_asked")]) as (agent, _):
        conversation = await agent.start("PZU", "pl")
        await send(agent, conversation, "Zgłoś szkodę")
        async with asyncio.timeout(2):
            assert await send(agent, conversation, "tak") == [Opened("SZK-000001", new=True)]
            assert await send(agent, conversation, "Daj człowieka") == [HandedOff("customer_asked")]
