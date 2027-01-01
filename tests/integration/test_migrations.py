"""The steps that make and change the tables, on the real Postgres (`make up` first, decision 0030).

Each test has a schema of its own and leaves nothing behind.
"""

import asyncio
import hashlib
import os
import shutil
import threading
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from psycopg import AsyncConnection
from psycopg.errors import LockNotAvailable, UndefinedFunction
from psycopg.sql import SQL, Identifier
from sqlalchemy.exc import OperationalError, ProgrammingError

from konsultant_ai.agent import store
from konsultant_ai.agent.handoff import HandOff
from konsultant_ai.agent.migrations.versions.v0001_first_tables import TABLES
from konsultant_ai.agent.store import (
    Store,
    create_tables,
    in_schema,
    lock_tables,
    open_pool,
    upgrade,
)
from konsultant_ai.config import Settings
from tests.fakes import POLICY

pytestmark = pytest.mark.integration

# What the next person who adds a column writes: the function of Alembic, and the view by hand.
NEW_COLUMN = """
import sqlalchemy as sa
from alembic import op
from konsultant_ai.agent.migrations.versions.v0001_first_tables import TABLES

revision, down_revision = "test", "0001"

def upgrade() -> None:
    topic = sa.Column("topic", sa.Text(), nullable=False, server_default="other")
    op.add_column("hand_offs", topic)
    op.execute("drop view for_consultant")
    op.execute(sa.text(TABLES[TABLES.index("create or replace view") :]))
"""
BROKEN = NEW_COLUMN + '    op.execute("select no_such_function()")\n'
A_CUSTOMER_WAITS = """
    with one as (insert into conversations values (gen_random_uuid(), 'PZU', 'pl') returning id)
    insert into hand_offs select id, 'r', 'w', 's', null, null, '{}', '{}' from one
"""


@pytest.fixture
async def dsn() -> AsyncGenerator[str]:
    schema = f"test_{uuid.uuid4().hex}"
    whole = Settings().postgres_dsn.get_secret_value()
    async with await AsyncConnection.connect(whole, autocommit=True) as connection:
        await connection.execute(SQL("create schema {}").format(Identifier(schema)))
        try:
            yield in_schema(whole, schema)
        finally:
            await connection.execute(SQL("drop schema {} cascade").format(Identifier(schema)))


async def ask(dsn: str, query: str) -> list[tuple[object, ...]]:
    async with await AsyncConnection.connect(dsn, autocommit=True) as connection:
        cursor = await connection.execute(query.encode())
        return await cursor.fetchall() if cursor.description else []


def with_a_step(text: str, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The steps of the service and one more, in a folder whose name Alembic could misread."""
    steps = folder / "100% steps"
    shutil.copytree(store.MIGRATIONS, steps)
    (steps / "versions" / "vtest.py").write_text(text, encoding="utf-8")
    monkeypatch.setattr(store, "MIGRATIONS", steps)


async def test_a_new_column_reaches_a_database_that_has_rows(
    dsn: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await create_tables(dsn, [POLICY])
    _ = await ask(dsn, A_CUSTOMER_WAITS)
    with_a_step(NEW_COLUMN, tmp_path, monkeypatch)
    await create_tables(dsn, [POLICY])
    assert await ask(dsn, "select customer_wants, topic from for_consultant") == [("w", "other")]
    assert await ask(dsn, "select version_num from alembic_version") == [("test",)]
    await create_tables(dsn, [POLICY])  # nothing is left to do


async def test_a_database_from_before_alembic_keeps_its_rows(dsn: str) -> None:
    """Such a database has the tables and no note of a step."""
    # The SQL of the service before Alembic (887459f). A step that has run is never changed: whoever
    # needs another column writes the next one, and this test goes on standing on the old tables.
    made_by_m7 = "01e4b1d6236df1a816700ab186bca2e9e8612bbebdd9ecd4f5c020cb49a38428"
    assert hashlib.sha256(TABLES.encode()).hexdigest() == made_by_m7
    _ = await ask(dsn, TABLES)
    _ = await ask(dsn, A_CUSTOMER_WAITS)
    await create_tables(dsn, [POLICY])
    assert await ask(dsn, "select customer_wants from for_consultant") == [("w",)]
    assert await ask(dsn, "select version_num from alembic_version") == [("0001",)]


async def test_a_step_that_breaks_leaves_nothing_behind(
    dsn: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await create_tables(dsn, [POLICY])
    with_a_step(BROKEN, tmp_path, monkeypatch)
    with pytest.raises(ProgrammingError) as broken:
        await create_tables(dsn, [POLICY])
    assert isinstance(broken.value.orig, UndefinedFunction)
    assert await ask(dsn, "select version_num from alembic_version") == [("0001",)]
    with pytest.raises(Exception, match="topic"):
        _ = await ask(dsn, "select topic from hand_offs")


async def test_a_step_gives_up_before_a_customer_has_to(
    dsn: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A turn has read `hand_offs`, the step waits for the whole table, and the turn then waits
    behind the step to save its hand-off. Postgres sees no deadlock: the turn has two connections.
    """
    await create_tables(dsn, [POLICY])
    with_a_step(NEW_COLUMN, tmp_path, monkeypatch)
    waiting = "select 1 from pg_locks where not granted and relation = 'hand_offs'::regclass"
    async with open_pool(dsn, 2) as pool, open_pool(dsn, 1) as turns, asyncio.timeout(20):
        service = Store(pool, turns)
        async with service.turn(await service.start("PZU", "pl")) as conversation:
            step = asyncio.create_task(asyncio.to_thread(upgrade, dsn))
            while not step.done() and not await ask(dsn, waiting):  # noqa: ASYNC110 (Postgres sends no event)
                await asyncio.sleep(0.05)
            hand_off = HandOff(reason="customer_asked", tools=[], failed=[])
            await service.hand_off(conversation, hand_off)
        with pytest.raises(OperationalError) as gave_up:
            await step
    assert isinstance(gave_up.value.orig, LockNotAvailable)
    assert await ask(dsn, "select reason from hand_offs") == [("customer_asked",)]
    assert await ask(dsn, "select version_num from alembic_version") == [("0001",)]
    await create_tables(dsn, [POLICY])  # run again, when nobody is being answered
    assert await ask(dsn, "select reason, topic from hand_offs") == [("customer_asked", "other")]


async def test_a_database_newer_than_the_code_is_left_alone(
    dsn: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The code of yesterday, after the steps of today."""
    with monkeypatch.context() as today:
        with_a_step(NEW_COLUMN, tmp_path, today)
        await create_tables(dsn, [POLICY])
    with pytest.raises(CommandError, match="test"):
        await create_tables(dsn, [POLICY])
    assert await ask(dsn, "select version_num from alembic_version") == [("test",)]
    assert await ask(dsn, "select topic from hand_offs") == []


async def test_the_first_tables_can_be_made_by_several_at_once(dsn: str) -> None:
    """LangGraph takes no lock for its own."""
    _ = await asyncio.gather(*(create_tables(dsn, [POLICY]) for _ in range(3)))
    assert await ask(dsn, "select number from policies") == [(POLICY.number,)]


async def test_the_tables_of_one_schema_do_not_wait_for_another(dsn: str) -> None:
    other = in_schema(Settings().postgres_dsn.get_secret_value(), "somebody_else")
    async with await AsyncConnection.connect(other, autocommit=True) as busy, asyncio.timeout(10):
        _ = await lock_tables(busy)  # no, when another run of this test has it: held all the same
        await create_tables(dsn, [POLICY])


async def test_the_steps_do_not_run_on_the_event_loop(
    dsn: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`make compare-agent` talks to others while one conversation gets its tables."""
    threads: list[threading.Thread] = []

    def noted(where: str) -> None:
        threads.append(threading.current_thread())
        upgrade(where)

    monkeypatch.setattr(store, "upgrade", noted)
    await create_tables(dsn, [POLICY])
    assert len(threads) == 1
    assert threads != [threading.current_thread()]


async def test_a_command_in_the_terminal_changes_the_database_of_the_settings(dsn: str) -> None:
    command_line = ("uv", "run", "--no-sync", "alembic", "upgrade", "head")
    run = await asyncio.create_subprocess_exec(
        *command_line, env=os.environ | {"POSTGRES_DSN": dsn}
    )
    assert await run.wait() == 0
    assert await ask(dsn, "select version_num from alembic_version") == [("0001",)]


async def test_steps_that_two_people_wrote_at_the_same_time_can_be_joined(tmp_path: Path) -> None:
    steps = tmp_path / "steps"
    shutil.copytree(store.MIGRATIONS, steps)
    for name in ("a", "b"):
        step = f'revision, down_revision = "{name}", "0001"\n'
        (steps / "versions" / f"v{name}.py").write_text(step, encoding="utf-8")
    config = Config()
    config.set_main_option("script_location", str(steps))
    _ = command.merge(config, ["a", "b"], message="both", rev_id="c")
    script = ScriptDirectory.from_config(config)
    assert script.get_heads() == ["c"]
    # What the template writes passes `make lint`.
    lint = ("uv", "run", "--no-sync", "ruff", "format", "--check", "--config", "pyproject.toml")
    run = await asyncio.create_subprocess_exec(*lint, script.get_revision("c").path)
    assert await run.wait() == 0


async def test_two_copies_of_the_service_can_start_together(
    dsn: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two processes, as two containers would be."""
    await create_tables(dsn, [POLICY])
    with_a_step(NEW_COLUMN, tmp_path, monkeypatch)
    code = (
        "import sys; from pathlib import Path; from konsultant_ai.agent import store; "
        "store.MIGRATIONS = Path(sys.argv[1]); store.upgrade(sys.argv[2])"
    )
    command = ("uv", "run", "--no-sync", "python", "-c", code, str(store.MIGRATIONS), dsn)
    both = [await asyncio.create_subprocess_exec(*command) for _ in range(2)]
    assert [await one.wait() for one in both] == [0, 0]
    assert await ask(dsn, "select version_num from alembic_version") == [("test",)]


async def test_many_databases_can_be_made_in_one_process() -> None:
    """`make compare-agent` gives tables to several conversations at once, and Alembic keeps what
    it is doing in variables of its module."""
    whole = Settings().postgres_dsn.get_secret_value()
    names = [f"test_{uuid.uuid4().hex}" for _ in range(6)]
    try:
        for name in names:
            _ = await ask(whole, f'create schema "{name}"')
        await asyncio.gather(*(asyncio.to_thread(upgrade, in_schema(whole, n)) for n in names))
        for name in names:
            assert await ask(in_schema(whole, name), "select * from alembic_version") == [("0001",)]
    finally:
        for name in names:
            _ = await ask(whole, f'drop schema "{name}" cascade')
