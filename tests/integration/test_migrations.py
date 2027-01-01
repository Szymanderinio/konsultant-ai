"""The steps that make and change the tables, on the real Postgres (`make up` first, decision 0030).

Each test has a schema of its own and leaves nothing behind.
"""

import asyncio
import shutil
import uuid
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest
from psycopg import AsyncConnection
from psycopg.errors import UndefinedFunction
from psycopg.sql import SQL, Identifier
from sqlalchemy.exc import ProgrammingError

from konsultant_ai.agent import store
from konsultant_ai.agent.migrations.versions.v0001_first_tables import TABLES
from konsultant_ai.agent.store import create_tables, in_schema, upgrade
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
    """The steps of the service and one more."""
    shutil.copytree(store.MIGRATIONS, folder / "steps")
    (folder / "steps" / "versions" / "vtest.py").write_text(text, encoding="utf-8")
    monkeypatch.setattr(store, "MIGRATIONS", folder / "steps")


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
