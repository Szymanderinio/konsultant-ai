"""Two answers to one paused conversation at the same moment (decision 0020).

    uv run python -m experiments.two_yeses

LangGraph pauses before a claim and goes on with the yes. Twenty times two yeses come at once: with
nothing around the graph, and with a lock on the row of the conversation and a look at its state.
Printed: how often the claim step ran, and how many claims there are without and with a unique key.
Needs Postgres (`make up`), asks no model and drops its tables.
"""
# LangGraph has types for these only in part.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false

import asyncio
import uuid
from typing import TypedDict, cast

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import START, StateGraph
from langgraph.types import Command, interrupt
from psycopg.errors import LockNotAvailable
from psycopg.sql import SQL, Identifier

from konsultant_ai.agent.store import in_schema, open_pool
from konsultant_ai.config import Settings

PAIRS = 20
TABLES = SQL("""
    create table talks (id text primary key);
    create table claims (talk text);
    create table claims_with_a_key (talk text primary key)
""")


class State(TypedDict):
    talk: str
    yes: bool


async def confirm(state: State) -> dict[str, bool]:
    return {"yes": cast(bool, interrupt(state["talk"]))}


async def pairs(dsn: str, locked: bool) -> str:
    ran = 0
    async with open_pool(dsn, 10) as pool:
        async with pool.connection() as connection:
            await connection.execute(TABLES, prepare=False)
        saver = AsyncPostgresSaver(pool)
        await saver.setup()

        async def open_claim(state: State) -> dict[str, bool]:
            nonlocal ran
            ran += 1
            await asyncio.sleep(0.05)  # another system takes a moment
            key = (state["talk"],)
            async with pool.connection() as connection:
                await connection.execute("insert into claims values (%s)", key)
                await connection.execute(
                    "insert into claims_with_a_key values (%s) on conflict do nothing", key
                )
            return {"yes": True}

        steps = StateGraph(State).add_node("confirm", confirm).add_node("open_claim", open_claim)
        steps = steps.add_edge(START, "confirm").add_edge("confirm", "open_claim")
        graph = steps.compile(checkpointer=saver)

        async def yes(talk: str) -> None:
            config = RunnableConfig(configurable={"thread_id": talk})
            if not locked:
                await graph.ainvoke(Command(resume=True), config, durability="sync")
                return
            async with pool.connection() as connection, connection.transaction():
                lock = "select id from talks where id = %s for update nowait"
                try:
                    await connection.execute(lock, (talk,))
                except LockNotAvailable:
                    return
                if (await graph.aget_state(config)).interrupts:
                    await graph.ainvoke(Command(resume=True), config, durability="sync")

        for number in range(PAIRS):
            talk = f"talk {number}"
            async with pool.connection() as connection:
                await connection.execute("insert into talks values (%s)", (talk,))
            config = RunnableConfig(configurable={"thread_id": talk})
            await graph.ainvoke(State(talk=talk, yes=False), config, durability="sync")
            _ = await asyncio.gather(yes(talk), yes(talk))

        async with pool.connection() as connection:
            query = """select (select count(*) from claims) as without,
                              (select count(*) from claims_with_a_key) as with_key"""
            row = cast(dict[str, int], await (await connection.execute(query)).fetchone())
    return f"ran {ran} times, {row['without']} claims without a unique key, {row['with_key']} with"


async def main() -> None:
    whole = Settings().postgres_dsn.get_secret_value()
    async with open_pool(whole, 1) as pool:
        for way in ("nothing around the graph", "a lock and a look at the state"):
            schema = Identifier(f"yeses_{uuid.uuid4().hex}")
            async with pool.connection() as connection:
                await connection.execute(SQL("create schema {}").format(schema))
                try:
                    own = in_schema(whole, schema.as_string().strip('"'))
                    print(f"{way}: {await pairs(own, locked=way.startswith('a lock'))}")
                finally:
                    await connection.execute(SQL("drop schema {} cascade").format(schema))


if __name__ == "__main__":
    asyncio.run(main())
