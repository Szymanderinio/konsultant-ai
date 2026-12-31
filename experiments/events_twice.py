"""One task for each customer, although Kafka may give a message twice (decision 0027).

    docker compose --profile events up -d --wait kafka postgres redis
    uv run --with confluent-kafka==2.16.2 python -m experiments.events_twice

Ten customers ask for a consultant. A process reads the messages and makes a task for each; at the
fifth customer it is killed, and a second process of the same group goes on. Printed for five ways
of saving: the tasks of the fifth customer and how many times that message came. Exits with 1 when
the chosen way does not give one task to everybody, or when the counter found nothing in the other
ways. Uses topics, a schema and Redis keys of its own; asks no model.
"""

import asyncio
import importlib
import json
import os
import signal
import sys
import uuid
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, Self, cast

from psycopg import AsyncConnection
from psycopg.rows import DictRow
from psycopg.sql import SQL, Identifier
from redis.asyncio import Redis

from konsultant_ai.agent.store import in_schema, open_pool
from konsultant_ai.config import Settings

BROKER = "127.0.0.1:59092"
CUSTOMERS = [f"customer-{number}" for number in range(1, 11)]
FIFTH = CUSTOMERS[4]
SESSION_MS = 6000  # the broker allows no less; the default of the client is 45 s
TTL_S = 3600
AT_ONCE = 5  # cases at the same moment, each a Python process
TABLES = SQL("""
    create table tasks (id bigint generated always as identity, customer text not null);
    create table done (message text primary key)
""")


class _Message(Protocol):
    def error(self) -> object: ...
    def key(self) -> bytes: ...
    def offset(self) -> int: ...


class _Consumer(Protocol):
    async def __aenter__(self) -> Self: ...
    async def __aexit__(self, *_: object) -> None: ...
    async def subscribe(self, topics: list[str]) -> None: ...
    async def poll(self, timeout: float) -> _Message | None: ...  # noqa: ASYNC109 -- its own name
    async def commit(self, *, message: _Message, asynchronous: bool) -> object: ...


class _Producer(Protocol):
    def produce(self, topic: str, *, key: str) -> None: ...
    def flush(self) -> int: ...


class _Kafka(Protocol):
    def Producer(self, settings: Mapping[str, object]) -> _Producer: ...


class _AsyncKafka(Protocol):
    def AIOConsumer(self, settings: Mapping[str, object]) -> _Consumer: ...


@dataclass(frozen=True, slots=True)
class Saving:
    """What a step may use. The place is where the group goes on reading after a crash."""

    connection: AsyncConnection[DictRow]
    redis: Redis
    prefix: str
    customer: str
    save_the_place: Callable[[], Awaitable[object]]
    kill_after: Callable[[int], None]


async def add_task(some: Saving) -> None:
    await some.connection.execute("insert into tasks (customer) values (%s)", (some.customer,))


async def place_first(some: Saving) -> None:
    await some.save_the_place()
    some.kill_after(1)
    await add_task(some)
    some.kill_after(2)


async def no_mark(some: Saving) -> None:
    await add_task(some)
    some.kill_after(1)
    await some.save_the_place()
    some.kill_after(2)


async def redis_first(some: Saving) -> None:
    if await some.redis.set(some.prefix + some.customer, "1", nx=True, ex=TTL_S):
        some.kill_after(1)
        await add_task(some)
        some.kill_after(2)
    await some.save_the_place()


async def redis_last(some: Saving) -> None:
    if not await some.redis.exists(some.prefix + some.customer):
        await add_task(some)
        some.kill_after(1)
        await some.redis.set(some.prefix + some.customer, "1", nx=True, ex=TTL_S)
        some.kill_after(2)
    await some.save_the_place()


async def one_transaction(some: Saving) -> None:
    async with some.connection.transaction():
        mark = "insert into done values (%s) on conflict do nothing returning message"
        if await (await some.connection.execute(mark, (some.customer,))).fetchone():
            some.kill_after(1)
            await add_task(some)
    some.kill_after(2)
    await some.save_the_place()


CHOSEN = "mark and task in one transaction"
WAYS: dict[str, Callable[[Saving], Awaitable[None]]] = {
    "place in the topic, then the task": place_first,
    "task, then the place, no mark": no_mark,
    "mark in Redis, then the task": redis_first,
    "task, then the mark in Redis": redis_last,
    CHOSEN: one_transaction,
}
CASES = ("killed after the first step", "killed after the second step", "sent twice, not killed")


async def consume(way: str, topic: str, dsn: str, last: int, kill_at: int) -> None:
    """Prints the key of every message it was given, then ends or is killed."""
    kafka = cast(_AsyncKafka, cast(object, importlib.import_module("confluent_kafka.aio")))
    consumer = kafka.AIOConsumer(
        {
            "bootstrap.servers": BROKER,
            "group.id": topic,
            "enable.auto.commit": False,
            "auto.offset.reset": "earliest",
            "session.timeout.ms": SESSION_MS,
        }
    )
    # from_url forwards **kwargs to the connection pool, which redis-py leaves untyped.
    redis = Redis.from_url(  # pyright: ignore[reportUnknownMemberType]
        Settings().redis_url.get_secret_value()
    )
    async with consumer, redis, open_pool(dsn, 1) as pool, pool.connection() as connection:
        await consumer.subscribe([topic])
        place = -1
        while place < last:
            message = await consumer.poll(1.0)
            if message is None:
                continue
            if message.error():
                raise SystemExit(str(message.error()))
            place, customer = message.offset(), message.key().decode()
            print(customer, flush=True)

            def kill_after(step: int, customer: str = customer) -> None:
                if customer == FIFTH and step == kill_at:
                    os.kill(os.getpid(), signal.SIGKILL)

            async def save_the_place(message: _Message = message) -> None:
                await consumer.commit(message=message, asynchronous=False)

            await WAYS[way](
                Saving(connection, redis, f"{topic}:", customer, save_the_place, kill_after)
            )


async def run(way: str, topic: str, dsn: str, last: int, kill_at: int) -> tuple[int, list[str]]:
    arguments = json.dumps([way, topic, dsn, last, kill_at])
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "experiments.events_twice", arguments,
        stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    async with asyncio.timeout(60):
        printed, _ = await process.communicate()
    return cast(int, process.returncode), printed.decode().split()


@dataclass(frozen=True, slots=True)
class Counted:
    tasks: Counter[str]
    delivered: int  # how many times the message of the fifth customer came

    @property
    def one_each(self) -> bool:
        return self.tasks == Counter(CUSTOMERS)


async def measure(way: str, case: str, whole: str) -> Counted:
    topic = f"hand-offs-{uuid.uuid4().hex}"
    keys: Sequence[str] = CUSTOMERS
    if case == CASES[2]:
        keys = [*CUSTOMERS[:5], FIFTH, *CUSTOMERS[5:]]
    kafka = cast(_Kafka, cast(object, importlib.import_module("confluent_kafka")))
    producer = kafka.Producer({"bootstrap.servers": BROKER, "enable.idempotence": True})
    for key in keys:
        producer.produce(topic, key=key)
    if await asyncio.to_thread(producer.flush):
        raise SystemExit("the broker did not take the messages")

    schema = f"events_{uuid.uuid4().hex}"
    own = in_schema(whole, schema)
    async with open_pool(whole, 1) as pool, pool.connection() as connection:
        await connection.execute(SQL("create schema {}").format(Identifier(schema)))
        try:
            async with open_pool(own, 1) as inside, inside.connection() as tables:
                await tables.execute(TABLES, prepare=False)
                kill_at = CASES.index(case) + 1
                code, delivered = await run(way, topic, own, len(keys) - 1, kill_at)
                if case != CASES[2]:
                    if code != -signal.SIGKILL:
                        raise SystemExit(f"{way}, {case}: it was not killed, exit code {code}")
                    code, again = await run(way, topic, own, len(keys) - 1, 0)
                    delivered += again
                if code:
                    raise SystemExit(f"{way}, {case}: exit code {code}")
                rows = await (await tables.execute("select customer from tasks")).fetchall()
        finally:
            await connection.execute(SQL("drop schema {} cascade").format(Identifier(schema)))
    tasks = Counter(cast(str, cast(dict[str, object], row)["customer"]) for row in rows)
    return Counted(tasks, delivered.count(FIFTH))


async def main() -> int:
    whole = Settings().postgres_dsn.get_secret_value()
    at_once = asyncio.Semaphore(AT_ONCE)

    async def one(way: str, case: str) -> Counted:
        async with at_once:
            return await measure(way, case, whole)

    pairs = [(way, case) for way in WAYS for case in CASES]
    counted = dict(
        zip(pairs, await asyncio.gather(*(one(way, case) for way, case in pairs)), strict=True)
    )
    print("Tasks of the fifth customer (how many times the message came)\n")
    print(f"| Way | {' | '.join(CASES)} |")
    print("|---" * (len(CASES) + 1) + "|")
    for way in WAYS:
        cells = [counted[way, case] for case in CASES]
        print(f"| {way} | {' | '.join(f'{c.tasks[FIFTH]} ({c.delivered})' for c in cells)} |")
    others = [c.tasks[FIFTH] for (way, _), c in counted.items() if way != CHOSEN]
    chosen = [counted[CHOSEN, case] for case in CASES]
    good = all(c.one_each and c.delivered == 2 for c in chosen)
    counter_works = min(others) == 0 and max(others) == 2
    print(f"\nOne task for each customer, each message of the fifth twice: {good}")
    print(f"The counter found a lost and a doubled task in the other ways: {counter_works}")
    return 0 if good and counter_works else 1


if __name__ == "__main__":
    if len(sys.argv) > 1:
        asyncio.run(consume(*cast(tuple[str, str, str, int, int], json.loads(sys.argv[1]))))
    else:
        raise SystemExit(asyncio.run(main()))
