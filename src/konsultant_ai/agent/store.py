"""What the agent keeps in Postgres next to the saved conversations of LangGraph.

make tables    # bring the tables up to date and load the invented customers
"""

import asyncio
import sys
import threading
import uuid
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, cast

from alembic import command
from alembic.config import Config
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg import AsyncConnection
from psycopg.conninfo import make_conninfo
from psycopg.errors import LockNotAvailable
from psycopg.rows import DictRow, dict_row
from psycopg_pool import AsyncConnectionPool

from konsultant_ai.agent.handoff import HandOff, Reason
from konsultant_ai.agent.policies import Policy, load_policies
from konsultant_ai.config import Settings

MIGRATIONS = Path(__file__).parent / "migrations"  # the steps that make the tables (0030)
TABLES_LOCK = 31  # next to the one in `migrations/env.py`
ONE_UPGRADE = threading.Lock()  # Alembic keeps what it is doing in variables of its module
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
    handed_off: Reason | None  # why a person answers now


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
        # By name: a step can add a column while the service runs.
        query = """
            select number, insurer, covers, car, valid_from, valid_to from policies
            where number = %s and insurer = %s
        """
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
            select insurer, language,
                   (select reason from hand_offs where conversation = conversations.id) as over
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
                cast(Reason | None, row["over"]),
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
        """Saved when the customer is told, and again when the model has written the summary. No
        text takes the place of one that is there, and a crisis is the reason that stays."""
        query = """
            insert into hand_offs (conversation, reason, customer_wants, summary, policy_number,
                                   claim_number, tools, failed)
            values (%(conversation)s, %(reason)s, %(customer_wants)s, %(summary)s,
                    %(policy_number)s, %(claim_number)s, %(tools)s, %(failed)s)
            on conflict (conversation) do update
            set customer_wants =
                    coalesce(nullif(excluded.customer_wants, ''), hand_offs.customer_wants),
                summary = coalesce(nullif(excluded.summary, ''), hand_offs.summary),
                reason = case excluded.reason when 'crisis' then 'crisis'
                         else hand_offs.reason end
        """
        async with self._pool.connection() as connection:
            await connection.execute(
                query, {"conversation": conversation.id, **hand_off.model_dump()}
            )


def in_schema(dsn: str, schema: str) -> str:
    """The same database with tables of its own, for a test or a measured conversation."""
    return make_conninfo(dsn, options=f"-c search_path={schema}")


def upgrade(dsn: str) -> None:
    """Every step that this database has not had yet, all of them or none."""
    config = Config(attributes={"dsn": dsn})
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    with ONE_UPGRADE:
        command.upgrade(config, "head")


async def lock_tables(connection: AsyncConnection) -> bool:
    """Until the connection closes. Of one schema: `make compare-agent` has many at once."""
    query = "select pg_try_advisory_lock(%s, hashtext(coalesce(current_schema(), '')))"
    found = await connection.execute(query, (TABLES_LOCK,))
    return await found.fetchone() == (True,)


async def create_tables(dsn: str, policies: Sequence[Policy]) -> None:
    """A policy that is already there stays as it is. Without a deadline: an index of LangGraph is
    built when every transaction in the database has ended, and each answer to a customer is one."""
    async with (
        await AsyncConnection.connect(dsn, autocommit=True, connect_timeout=WAIT_S) as alone,
        open_pool(dsn, 1, deadline=False) as pool,
    ):
        # LangGraph takes no lock for its tables. Asked again and again: a query that waits for a
        # lock is a transaction too, and the index of the one who has it would wait for its end.
        while not await lock_tables(alone):  # noqa: ASYNC110 (the other one may be in another process)
            await asyncio.sleep(0.1)
        await AsyncPostgresSaver(pool).setup()
        await asyncio.to_thread(upgrade, dsn)
        async with pool.connection() as connection, connection.cursor() as cursor:
            await cursor.executemany(
                """insert into policies values (%(number)s, %(insurer)s, %(covers)s, %(car)s,
                %(valid_from)s, %(valid_to)s) on conflict do nothing""",
                [policy.model_dump() for policy in policies],
            )


def main() -> int:
    policies = load_policies()
    asyncio.run(create_tables(Settings().postgres_dsn.get_secret_value(), policies))
    print(f"the tables are up to date, with {len(policies)} invented policies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
