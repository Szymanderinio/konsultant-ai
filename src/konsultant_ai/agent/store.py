"""What the agent keeps in Postgres next to the saved conversations of LangGraph.

make tables    # create the tables and load the invented customers
"""

import asyncio
import sys
import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from typing import Literal, LiteralString, cast

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection
from psycopg.conninfo import make_conninfo
from psycopg.errors import LockNotAvailable
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from konsultant_ai.agent.handoff import HandOff
from konsultant_ai.agent.policies import Policy, load_policies
from konsultant_ai.config import Settings

TABLES: LiteralString = """
create table if not exists policies (
    number text primary key,
    insurer text not null,
    covers text not null,
    car text not null,
    valid_from date not null,
    valid_to date not null
);
create table if not exists conversations (
    id uuid primary key,
    insurer text not null,
    language text not null,
    created_at timestamptz not null default now()
);
create table if not exists claims (
    id bigint generated always as identity primary key,
    policy_number text not null references policies,
    event_date date not null,
    description text not null,
    conversation uuid not null references conversations,
    created_at timestamptz not null default now(),
    unique (policy_number, event_date)
);
create table if not exists sent_claims (
    conversation uuid primary key references conversations
);
create table if not exists originals (
    conversation uuid not null references conversations,
    placeholder text not null,
    value text not null,
    primary key (conversation, placeholder)
);
create table if not exists hand_offs (
    conversation uuid primary key references conversations,
    reason text not null,
    customer_wants text not null,
    summary text not null,
    policy_number text,
    claim_number text,
    tools text[] not null,
    failed text[] not null,
    created_at timestamptz not null default now()
);
create or replace view for_consultant as
    select hand_offs.*, coalesce(
        (select jsonb_object_agg(placeholder, value) from originals
         where originals.conversation = hand_offs.conversation), '{}') as originals
    from hand_offs;
"""

WAIT_S = 2  # for a free connection: then the customer is asked to try again
QUERY_MS = 5000

type Pool = AsyncConnectionPool[AsyncConnection[DictRow]]
type Language = Literal["pl", "en"]


def open_pool(dsn: str, size: int, *, deadline: bool = True) -> Pool:
    """Connections as the checkpointer of LangGraph needs them."""
    return AsyncConnectionPool(
        dsn,
        min_size=0,  # none before the first customer
        max_size=size,
        open=False,
        timeout=WAIT_S,
        kwargs={
            "autocommit": True,
            "prepare_threshold": 0,
            "row_factory": dict_row,
            "connect_timeout": WAIT_S,
            "tcp_user_timeout": QUERY_MS,  # for a Postgres that is gone, on Linux only
        },
        configure=_with_a_deadline if deadline else None,
    )


async def _with_a_deadline(connection: AsyncConnection[DictRow]) -> None:
    """LangGraph waits for its reads and writes for ever."""
    await connection.execute("select set_config('statement_timeout', %s, false)", (str(QUERY_MS),))


def open_saver(pool: Pool) -> AsyncPostgresSaver:
    """Without this None LangGraph builds any Python type that it finds in the database."""
    return AsyncPostgresSaver(pool, serde=JsonPlusSerializer(allowed_msgpack_modules=None))


@dataclass(frozen=True, slots=True)
class Conversation:
    id: uuid.UUID
    insurer: str
    language: Language
    handed_off: bool  # a person answers now


@dataclass(frozen=True, slots=True)
class Claim:
    """What the customer reads before the yes, and what is saved after it."""

    policy_number: str
    event_date: date
    description: str


class UnknownConversationError(Exception):
    pass


class BusyError(Exception):
    """Another message of this conversation is being answered."""


class Store:
    def __init__(self, pool: Pool, turns: Pool) -> None:
        """`turns` holds a connection for every message that is being answered. In one pool they
        could take all connections and then wait for each other."""
        self._pool: Pool = pool
        self._turns: Pool = turns

    async def policy(self, number: str, insurer: str) -> Policy | None:
        """The line of one insurer does not see the customers of another."""
        query = "select * from policies where number = %s and insurer = %s"
        async with self._pool.connection() as connection:
            row = await (await connection.execute(query, (number, insurer))).fetchone()
        return Policy.model_validate(row) if row else None

    async def open_claim(self, claim: Claim, conversation: Conversation) -> tuple[str, bool]:
        """The number of the claim, and whether it is new: one policy has one claim a day."""
        insert = """
            insert into claims (policy_number, event_date, description, conversation)
            values (%s, %s, %s, %s) on conflict (policy_number, event_date) do nothing returning id
        """
        find = "select id from claims where policy_number = %s and event_date = %s"
        day = (claim.policy_number, claim.event_date)
        async with self._pool.connection() as connection:
            values = (*day, claim.description, conversation.id)
            new = await (await connection.execute(insert, values)).fetchone()
            row = new or await (await connection.execute(find, day)).fetchone()
        if row is None:
            raise LookupError("the claim is neither new nor there")
        return f"SZK-{cast(int, row['id']):06}", new is not None

    async def start(self, insurer: str, language: Language) -> uuid.UUID:
        conversation = uuid.uuid4()
        query = "insert into conversations (id, insurer, language) values (%s, %s, %s)"
        async with self._pool.connection() as connection:
            await connection.execute(query, (conversation, insurer, language))
        return conversation

    @asynccontextmanager
    async def turn(self, conversation: uuid.UUID) -> AsyncGenerator[Conversation]:
        """The conversation, locked until its message is answered. The stronger `for update` would
        make a new claim or hand-off wait: their foreign key looks at this row."""
        query = """
            select insurer, language, exists (select from hand_offs where conversation = id) as over
            from conversations where id = %s for no key update nowait
        """
        async with self._turns.connection() as connection, connection.transaction():
            try:
                row = await (await connection.execute(query, (conversation,))).fetchone()
            except LockNotAvailable as error:
                raise BusyError from error
            if row is None:
                raise UnknownConversationError
            yield Conversation(
                conversation,
                cast(str, row["insurer"]),
                cast(Language, row["language"]),
                cast(bool, row["over"]),
            )

    async def originals(self, conversation: Conversation) -> dict[str, str]:
        """The phone and plate numbers behind the placeholders of this conversation."""
        query = "select placeholder, value from originals where conversation = %s"
        async with self._pool.connection() as connection:
            found = await (await connection.execute(query, (conversation.id,))).fetchall()
        return {cast(str, row["placeholder"]): cast(str, row["value"]) for row in found}

    async def keep_originals(self, conversation: Conversation, originals: dict[str, str]) -> None:
        query = "insert into originals values (%s, %s, %s) on conflict do nothing"
        async with self._pool.connection() as connection, connection.cursor() as cursor:
            await cursor.executemany(query, [(conversation.id, *one) for one in originals.items()])

    async def claim_was_sent(self, conversation: Conversation) -> None:
        """The customer has the data of the claim in front of them, and may say yes to it."""
        query = "insert into sent_claims values (%s) on conflict do nothing"
        async with self._pool.connection() as connection:
            await connection.execute(query, (conversation.id,))

    async def take_sent_claim(self, conversation: Conversation) -> bool:
        """Whether the last thing sent was a claim. Only the first message after it gets a yes."""
        query = "delete from sent_claims where conversation = %s returning conversation"
        async with self._pool.connection() as connection:
            row = await (await connection.execute(query, (conversation.id,))).fetchone()
        return row is not None

    async def hand_off(self, conversation: Conversation, hand_off: HandOff) -> None:
        """Saved when the customer is told, and again when the model has written the summary."""
        query = """
            insert into hand_offs (conversation, reason, customer_wants, summary, policy_number,
                                   claim_number, tools, failed)
            values (%(conversation)s, %(reason)s, %(customer_wants)s, %(summary)s,
                    %(policy_number)s, %(claim_number)s, %(tools)s, %(failed)s)
            on conflict (conversation) do update
            set customer_wants = excluded.customer_wants, summary = excluded.summary
        """
        async with self._pool.connection() as connection:
            await connection.execute(
                query, {"conversation": conversation.id, **hand_off.model_dump()}
            )


def in_schema(dsn: str, schema: str) -> str:
    """The same database with tables of its own, for a test or a measured conversation."""
    return make_conninfo(dsn, options=f"-c search_path={schema}")


async def create_tables(dsn: str, policies: Sequence[Policy]) -> None:
    """A policy that is already there stays as it is. Without a deadline: an index of LangGraph is
    built when every transaction in the database has ended, and each answer to a customer is one."""
    async with open_pool(dsn, 1, deadline=False) as pool:
        await AsyncPostgresSaver(pool).setup()
        async with pool.connection() as connection:
            await connection.execute(TABLES, prepare=False)  # several commands in one
            async with connection.cursor() as cursor:
                await cursor.executemany(
                    """insert into policies values (%(number)s, %(insurer)s, %(covers)s, %(car)s,
                    %(valid_from)s, %(valid_to)s) on conflict do nothing""",
                    [policy.model_dump() for policy in policies],
                )


def main() -> int:
    policies = load_policies()
    asyncio.run(create_tables(Settings().postgres_dsn.get_secret_value(), policies))
    print(f"the tables are there, with {len(policies)} invented policies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
