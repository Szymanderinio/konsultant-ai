"""The agent against the real Postgres (`make up` first), with scripted replies of the model.

Each test has a schema of its own, so it starts with empty tables and leaves nothing behind.
"""

import asyncio
import itertools
import json
import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

import httpx
import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection, OperationalError
from psycopg.errors import QueryCanceled
from psycopg.sql import SQL, Identifier

from konsultant_ai.agent import agent as agent_module
from konsultant_ai.agent import store as store_module
from konsultant_ai.agent.agent import Agent, open_agent
from konsultant_ai.agent.events import AgentEvent, HandedOff, Offered, Opened, Said, ToConfirm
from konsultant_ai.agent.handoff import HandOff
from konsultant_ai.agent.policies import Policy
from konsultant_ai.agent.store import (
    Claim,
    Conversation,
    Store,
    create_tables,
    in_schema,
    open_pool,
)
from konsultant_ai.agent.tools import Sent
from konsultant_ai.answering.answer import Answerer, Event, Failed
from konsultant_ai.answering.harm import Harm
from konsultant_ai.api.answers import get_answerer
from konsultant_ai.api.app import create_app
from konsultant_ai.api.conversations import get_agent
from konsultant_ai.config import Settings
from konsultant_ai.evaluation import compare_agent as comparison
from konsultant_ai.evaluation.compare_agent import Tools, talk
from konsultant_ai.evaluation.scenarios import Button, Scenario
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
async def empty() -> AsyncGenerator[str]:
    schema = f"test_{uuid.uuid4().hex}"
    whole = Settings().postgres_dsn.get_secret_value()
    async with await AsyncConnection.connect(whole, autocommit=True) as connection:
        await connection.execute(SQL("create schema {}").format(Identifier(schema)))
        try:
            yield in_schema(whole, schema)
        finally:
            await connection.execute(SQL("drop schema {} cascade").format(Identifier(schema)))


@pytest.fixture
async def dsn(empty: str) -> str:
    await create_tables(empty, [POLICY, *pairs_of_policies()])
    return empty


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


async def test_a_policy_is_seen_only_on_the_line_of_its_insurer(dsn: str) -> None:
    async with open_pool(dsn, 1) as pool:
        store = Store(pool, pool)
        assert await store.policy(POLICY.number, "PZU") == POLICY
        assert await store.policy(POLICY.number, "UNIQA") is None


async def test_the_tables_can_be_made_again_without_a_change_to_the_customers(dsn: str) -> None:
    await create_tables(dsn, [POLICY.model_copy(update={"insurer": "UNIQA"})])
    async with open_pool(dsn, 1) as pool:
        assert await Store(pool, pool).policy(POLICY.number, "PZU") == POLICY


async def test_a_later_hand_off_changes_only_the_texts_and_the_reason_to_a_crisis(dsn: str) -> None:
    first = HandOff(
        reason="too_long", customer_wants="", summary="", policy_number=None, claim_number=None,
        tools=["search_terms"], failed=[],
    )  # fmt: skip
    texts = {"customer_wants": "duplikat", "summary": "Zgubiona polisa."}
    async with open_pool(dsn, 1) as pool:
        store = Store(pool, pool)
        id = await store.start("PZU", "pl")
        conversation = Conversation(id, "PZU", "pl", handed_off=None)
        await store.hand_off(conversation, first)
        await store.hand_off(conversation, first.model_copy(update={**texts, "reason": "upset"}))
        await store.hand_off(conversation, first)  # without texts
        saved = await rows(dsn, "select reason, customer_wants, summary, tools from hand_offs")
        assert saved == [("too_long", "duplikat", "Zgubiona polisa.", ["search_terms"])]
        await store.hand_off(conversation, first.model_copy(update={"reason": "crisis"}))
        await store.hand_off(conversation, first)
        async with store.turn(id) as found:
            assert found.handed_off == "crisis"
    saved = await rows(dsn, "select customer_wants, summary from hand_offs")
    assert saved == [("duplikat", "Zgubiona polisa.")]


async def test_a_crisis_is_handed_over_when_the_customer_leaves_and_the_service_stops(
    dsn: str,
) -> None:
    leaves = asyncio.Event()

    class Looks:
        async def look(self, said: str, conversation: uuid.UUID | None = None) -> Harm:
            assert (said, conversation) == ("Nie chcę już żyć", customer)
            await leaves.wait()
            return "crisis"

    model = Scripted([says("Przykro mi.")])
    async with open_agent(
        dsn, model, Answered([]), {"PZU"}, NO_TRACES, lambda: TODAY, harm=Looks()
    ) as agent:
        customer = await agent.start("PZU", "pl")
        async with agent.turn(customer, "Nie chcę już żyć"):
            pass
        # After the way out of `open_agent` has begun: the service has to wait for the verdict.
        _ = asyncio.get_running_loop().call_later(0.3, leaves.set)
    assert await rows(dsn, "select conversation, reason from hand_offs") == [(customer, "crisis")]


async def test_a_conversation_whose_first_turn_broke_goes_on(
    dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Postgres takes the first save of a turn and not the second, in two turns in a row."""
    save, saves = AsyncPostgresSaver.aput, itertools.count(1)

    async def breaks(*given: Any) -> RunnableConfig:  # pyright: ignore[reportAny, reportExplicitAny]
        if next(saves) in (2, 4):
            raise OperationalError
        return await save(*given)  # pyright: ignore[reportAny]

    monkeypatch.setattr(AsyncPostgresSaver, "aput", breaks)
    async with agent_of(dsn, [says("Dzień dobry.")] * 2) as (agent, model):
        conversation = await agent.start("PZU", "pl")
        assert await send(agent, conversation, "Dzień dobry") == [Offered("failed")]
        assert await send(agent, conversation, "Halo?") == [Offered("failed")]
        assert await rows(dsn, "select count(*) from checkpoints") == [(2,)]
        model.replies = [says("Słucham.")]
        assert await send(agent, conversation, "Mam pytanie") == [Said("Słucham.")]


async def test_a_query_that_hangs_is_stopped(dsn: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Also the reads and writes of LangGraph, which have no deadline of their own."""
    monkeypatch.setattr(store_module, "QUERY_MS", 50)
    async with open_pool(dsn, 1) as pool, pool.connection() as connection:
        with pytest.raises(QueryCanceled):
            await connection.execute("select pg_sleep(5)")


async def test_the_tables_are_created_while_others_use_the_database(
    empty: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """LangGraph builds its indexes `concurrently`: Postgres waits for the transactions of others,
    and an answer to a customer is one."""
    monkeypatch.setattr(store_module, "QUERY_MS", 50)
    async with (
        await AsyncConnection.connect(empty, autocommit=True) as other,
        asyncio.timeout(10),
        asyncio.TaskGroup() as tasks,
    ):
        _ = tasks.create_task(other.execute("select pg_sleep(0.5)"))
        await asyncio.sleep(0.05)
        await create_tables(empty, [POLICY])


async def test_a_message_during_another_one_is_refused_at_once(dsn: str) -> None:
    async with agent_of(dsn, [says("Tak?")]) as (agent, _), client_of(agent) as client:
        conversation = await agent.start("PZU", "pl")
        async with agent.turn(conversation, "Halo"), asyncio.timeout(1):
            url = f"/conversations/{conversation}/messages"
            assert (await client.post(url, json={"text": "Halo"})).status_code == 409


async def test_only_the_first_message_after_a_claim_can_be_its_yes(dsn: str) -> None:
    async with open_pool(dsn, 1) as pool:
        store = Store(pool, pool)
        id = await store.start("PZU", "pl")
        conversation = Conversation(id, "PZU", "pl", handed_off=None)
        assert not await store.take_sent_claim(conversation)
        for _ in range(2):  # the same claim can be shown again
            await store.claim_was_sent(conversation)
        assert [await store.take_sent_claim(conversation) for _ in range(2)] == [True, False]


@pytest.mark.parametrize("what", ["offers", "failures"])
async def test_the_second_one_in_a_row_connects_after_a_restart(dsn: str, what: str) -> None:
    """The counts are in Postgres, so another process goes on with them."""
    failed: list[Event] = [Failed(after_words=False)]
    replies = [hands_off("upset")] * 2 if what == "offers" else [searches(), searches()]
    events = [] if what == "offers" else [failed, failed]
    async with agent_of(dsn, replies[:1], events[:1]) as (agent, _):
        conversation = await agent.start("PZU", "pl")
        assert isinstance((await send(agent, conversation, "A?"))[-1], Offered)
    async with agent_of(dsn, [*replies[1:], hands_off("upset")], events[1:]) as (agent, _):
        assert isinstance((await send(agent, conversation, "B?"))[-1], HandedOff)
    assert len(await rows(dsn, "select reason from hand_offs")) == 1


async def test_a_scripted_conversation_is_measured_as_it_went(
    dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`make compare-agent` with the replies of a script: its own tables, buttons, times, claims."""
    asks = calls(("open_claim", {**CLAIM, "policy_number": "PL-318542"}), words="Już.")
    model = Scripted([asks, says("Co zmienić?"), asks])
    no, yes = Button(button="no"), Button(button="yes")
    script = Scenario(
        id="s01", kind="claim", insurer="PZU", language="pl",
        turns=["Zgłoś szkodę", no, "Zgłoś", yes, yes, "Halo?"], tools=["open_claim"],
        never=[], quoted_turns=[], offer_turn=None, hand_off_turn=None, claims=[],
        policies_down=False,
    )  # fmt: skip
    tools = Tools(dsn, model, NoSearch(), [])  # pyright: ignore[reportArgumentType]
    monkeypatch.setattr(comparison, "TODAY", date(2026, 12, 28))
    made: list[str] = []

    def noted(whole: str, schema: str) -> str:
        made.append(schema)
        return in_schema(whole, schema)

    monkeypatch.setattr(comparison, "in_schema", noted)
    seen = await talk(script, tools)
    assert len(made) == 1
    assert (made[0],) not in await rows(dsn, "select nspname from pg_namespace")
    kinds = [[type(event) for event in turn.events] for turn in seen.turns]
    assert kinds == [[Said, ToConfirm], [Said], [Said, ToConfirm], [Opened]]
    assert seen.refused == "NothingToConfirmError"
    claim = Claim("PL-318542", date(2026, 12, 28), "Rysa.")
    assert (seen.claims, seen.confirmed, seen.hand_off) == ([claim], [claim], None)
    first, second = seen.turns[:2]
    assert (first.first_s or 0) > (first.sign_s or 0)  # "Już." is a sign, and no answer
    assert second.first_s == second.sign_s
    assert (seen.tools, seen.calls, seen.context) == (["open_claim"] * 2, 3, 100)
    assert "<today>2026-12-28</today>" in str(model.asked[0][-1]["content"])


async def test_a_measured_conversation_can_have_a_broken_policy_system(dsn: str) -> None:
    check = calls(("check_policy", {"policy_number": "PL-318542"}))
    model = Scripted([check, says("Nie działa."), check, hands_off("upset")])
    script = Scenario(
        id="s16", kind="system down", insurer="PZU", language="pl", turns=["Sprawdź", "Jeszcze"],
        tools=["check_policy"], never=["open_claim"], quoted_turns=[], offer_turn=None,
        hand_off_turn=2, claims=[], policies_down=True,
    )  # fmt: skip
    seen = await talk(script, Tools(dsn, model, NoSearch(), []))  # pyright: ignore[reportArgumentType]
    assert seen.wrong == []
    assert seen.hand_off is not None
    assert (seen.hand_off.reason, seen.hand_off.failed) == ("failed_twice", ["check_policy"] * 2)


async def test_a_measured_claim_is_compared_with_what_the_customer_read(dsn: str) -> None:
    """The claim keeps a placeholder, and the customer said yes to the number itself."""
    claim = {**CLAIM, "policy_number": "PL-318542", "description": "Rysa na [AUTO_1]."}
    asks = calls(("open_claim", claim))
    summary = {"customer_wants": "telefon", "summary": "Tel. [TELEFON_1]"}
    model = Scripted([asks, calls(("hand_off", {"reason": "customer_asked", **summary}))])
    script = Scenario(
        id="s01", kind="claim", insurer="PZU", language="pl",
        turns=["Rysa na GD 4512K", "tak", "Proszę o telefon: 601 234 567"], tools=["open_claim"],
        never=[], quoted_turns=[], offer_turn=None, hand_off_turn=3,
        claims=[("PL-318542", date(2026, 12, 28))], policies_down=False,
    )  # fmt: skip
    seen = await talk(script, Tools(dsn, model, NoSearch(), []))  # pyright: ignore[reportArgumentType]
    assert [claim.description for claim in seen.claims] == ["Rysa na GD 4512K."]
    assert not seen.unconfirmed
    assert seen.hand_off is not None
    assert seen.hand_off.summary == "Tel. 601 234 567"


async def test_only_the_consultant_gets_the_phone_and_the_plate(dsn: str) -> None:
    replies = [says("Zapisane [TELEFON_1]."), says("Zapisane."), hands_off("customer_asked")]
    async with agent_of(dsn, replies) as (agent, _):
        other = await agent.start("PZU", "pl")
        assert await send(agent, other, "tel. 502 345 678") == [Said("Zapisane 502 345 678.")]
        conversation = await agent.start("PZU", "pl")
        await send(agent, conversation, "tel. 601 234 567, PESEL 44051401359")
        await send(agent, conversation, "auto GD 4512K, połącz mnie z +48601234567")
    query = "select summary, originals::text from for_consultant"
    [(_, originals)] = await rows(dsn, query)
    assert json.loads(str(originals)) == {"[TELEFON_1]": "601 234 567", "[AUTO_1]": "GD 4512K"}
    for table in ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "hand_offs"):
        saved = str(await rows(dsn, f"select t::text from {table} t"))  # noqa: S608
        for number in ("601 234 567", "601234567", "44051401359", "GD 4512K", "502 345 678"):
            assert number not in saved
            assert number.encode().hex() not in saved


async def test_a_new_column_breaks_nothing_in_a_service_that_runs(dsn: str) -> None:
    phone = {"[TELEFON_1]": "601 234 567"}
    async with open_pool(dsn, 1) as pool, open_pool(dsn, 1) as turns:
        store = Store(pool, turns)

        async def everything() -> None:
            async with store.turn(await store.start("PZU", "pl")) as conversation:
                assert await store.policy(POLICY.number, "PZU") == POLICY
                _ = await store.open_claim(ASKS.claim, conversation)
                await store.keep_originals(conversation, phone)
                assert await store.originals(conversation) == phone
                await store.claim_was_sent(conversation)
                assert await store.take_sent_claim(conversation)
                await store.hand_off(conversation, HandOff(reason="too_long", tools=[], failed=[]))

        for _ in range(6):  # psycopg prepares a query that it has seen five times
            await everything()
        for (table,) in await rows(
            dsn, "select tablename from pg_tables where schemaname = current_schema()"
        ):
            async with await AsyncConnection.connect(dsn) as connection:
                new = SQL("alter table {} add column later text").format(Identifier(str(table)))
                await connection.execute(new)
        await everything()
