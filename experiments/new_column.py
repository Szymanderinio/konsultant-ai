"""How does a new column reach a database that already has rows? Four ways on a real Postgres.

    docker compose up -d --wait postgres
    uv run python -m experiments.new_column

The first tables get a customer and a hand-off, then `hand_offs` gets a column `topic`. The ways:
SQL with numbers and a small loop of our own; Alembic with SQL written by hand; Alembic with its own
functions, and SQL only for the view; Alembic with models of SQLAlchemy, which writes the change
itself. LangGraph has its tables in the same database, so
each one has them too. Everything happens in databases of its own, which are dropped at the end.
"""

import re
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import LiteralString, cast

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import sql

from konsultant_ai.agent.migrations.versions.v0001_first_tables import TABLES
from konsultant_ai.config import Settings

LOCK = 30  # any number: every copy of the program asks for the same one
VIEW: LiteralString = TABLES[TABLES.index("create or replace view") :]
ADD: LiteralString = "alter table hand_offs add column topic text not null default 'other';"
WITH_VIEW: LiteralString = f"{ADD}\ndrop view for_consultant;\n{VIEW}"
BROKEN: LiteralString = "alter table hand_offs add column half text; select no_such_function();"
# The same two steps in the functions of Alembic, which has none for a view.
OWN = {
    WITH_VIEW: f"""
    topic = sa.Column("topic", sa.Text(), nullable=False, server_default="other")
    op.add_column("hand_offs", topic)
    op.execute("drop view for_consultant")
    op.execute(sa.text({VIEW!r}))
""",
    BROKEN: """
    op.add_column("hand_offs", sa.Column("half", sa.Text()))
    op.execute("select no_such_function()")
""",
}

NUMBERED = """
import sys
import psycopg

def migrate(dsn, steps):
    with psycopg.connect(dsn, autocommit=True) as db:
        db.execute("select pg_advisory_lock({lock})")
        db.execute("create table if not exists migrations (v integer primary key)")
        done = db.execute("select coalesce(max(v), -1) from migrations").fetchone()[0]
        for v, step in enumerate(steps):
            if v > done:
                with db.transaction():
                    db.execute(step, prepare=False)
                    db.execute("insert into migrations values (%s)", (v,))

migrate(sys.argv[1], {steps!r})
"""

ENV = """
from alembic import context
from sqlalchemy import create_engine
{models}
engine = create_engine(context.config.get_main_option("sqlalchemy.url"))
with engine.connect() as connection:
    known = {metadata}
    context.configure(
        connection=connection,
        target_metadata=known,
        include_name=lambda name, kind, _: {every} or kind != "table" or name in known.tables,
    )
    with context.begin_transaction():
        {lock}
        context.run_migrations()
"""
VERSION = """
from alembic import op
import sqlalchemy as sa
revision, down_revision = {revision!r}, {down!r}
def upgrade():
    op.execute(sa.text({sql!r}))
"""
MODELS = """
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

class Base(DeclarativeBase): pass

class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[sa.Uuid] = mapped_column(sa.Uuid, primary_key=True)
    insurer: Mapped[str] = mapped_column(sa.Text)
    language: Mapped[str] = mapped_column(sa.Text)
    created_at: Mapped[sa.DateTime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )

class HandOff(Base):
    __tablename__ = "hand_offs"
    conversation: Mapped[sa.Uuid] = mapped_column(
        sa.ForeignKey("conversations.id"), primary_key=True
    )
    reason: Mapped[str] = mapped_column(sa.Text)
    customer_wants: Mapped[str] = mapped_column(sa.Text)
    summary: Mapped[str] = mapped_column(sa.Text)
    policy_number: Mapped[str | None] = mapped_column(sa.Text)
    claim_number: Mapped[str | None] = mapped_column(sa.Text)
    tools: Mapped[list[str]] = mapped_column(ARRAY(sa.Text))
    failed: Mapped[list[str]] = mapped_column(ARRAY(sa.Text))
    created_at: Mapped[sa.DateTime] = mapped_column(
        sa.DateTime(timezone=True), server_default=sa.func.now()
    )
    topic: Mapped[str] = mapped_column(sa.Text, server_default="other")
"""


type Way = Callable[[Path, str, Sequence[str]], list[str]]  # the command that changes a database


def start(command: Sequence[str]) -> subprocess.Popen[str]:
    pipe = subprocess.PIPE
    return subprocess.Popen([sys.executable, *command], stdout=pipe, stderr=pipe, text=True)  # noqa: S603


def ended(process: subprocess.Popen[str]) -> tuple[int, str]:
    out, err = process.communicate(timeout=60)
    lines = (err or out).strip().split("\n")
    return process.returncode, next((x for x in lines if "psycopg.errors" in x), lines[-1])


MAKO = '''"""${message}"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
def upgrade():
    ${upgrades if upgrades else "pass"}
'''


def numbered(folder: Path, dsn: str, steps: Sequence[str]) -> list[str]:
    file = folder / "numbered.py"
    _ = file.write_text(NUMBERED.format(lock=LOCK, steps=list(steps)), encoding="utf-8")
    return [str(file), dsn]


def alembic(
    folder: Path,
    dsn: str,
    steps: Sequence[str],
    models: str = "",
    lock: str = "pass",
    *,
    every: bool = False,
) -> list[str]:
    """`every`: compare all tables with the models, also those that have none."""
    versions = folder / "migrations" / "versions"
    versions.mkdir(parents=True, exist_ok=True)
    env = ENV.format(
        models=models, metadata="Base.metadata" if models else "None", lock=lock, every=every
    )
    _ = (folder / "migrations" / "env.py").write_text(env, encoding="utf-8")
    _ = (folder / "migrations" / "script.py.mako").write_text(MAKO, encoding="utf-8")
    for i, step in enumerate(steps):
        down = f"{i - 1:03}" if i else None
        text = VERSION.format(revision=f"{i:03}", down=down, sql=step)
        _ = (versions / f"{i:03}.py").write_text(text, encoding="utf-8")
    url = "postgresql+psycopg://" + dsn.removeprefix("postgresql://")
    ini = f"[alembic]\nscript_location = {folder / 'migrations'}\nsqlalchemy.url = {url}\n"
    _ = (folder / "alembic.ini").write_text(ini, encoding="utf-8")
    return ["-m", "alembic", "-c", str(folder / "alembic.ini"), "upgrade", "head"]


def alembic_with_a_lock(folder: Path, dsn: str, steps: Sequence[str]) -> list[str]:
    lock = f"connection.exec_driver_sql('select pg_advisory_xact_lock({LOCK})')"
    return alembic(folder, dsn, steps, lock=lock)


def alembic_own_functions(folder: Path, dsn: str, steps: Sequence[str]) -> list[str]:
    command = alembic_with_a_lock(folder, dsn, steps)
    step = folder / "migrations" / "versions" / "001.py"
    head, _, _ = step.read_text(encoding="utf-8").partition("    op.execute")
    _ = step.write_text(head + OWN[steps[1]].lstrip("\n"), encoding="utf-8")
    return command


def alembic_with_models(
    folder: Path, dsn: str, steps: Sequence[str], *, every: bool = False
) -> list[str]:
    """The second step is not taken from `steps`: Alembic compares the models with the database."""
    upgrade = alembic(folder, dsn, steps[:1], MODELS, every=every)
    if len(steps) > 1:
        for command in (upgrade, [*upgrade[:4], "revision", "--autogenerate", "--rev-id", "001"]):
            code, last = ended(start(command))
            if code:
                raise SystemExit(last)
    return upgrade


WAYS: dict[str, Way] = {
    "numbered SQL, a loop of our own": numbered,
    "Alembic, SQL by hand": alembic,
    "Alembic, SQL by hand, with a lock": alembic_with_a_lock,
    "Alembic, its own functions, with a lock": alembic_own_functions,
    "Alembic, SQLAlchemy models": alembic_with_models,
}


def with_rows(name: str, admin: psycopg.Connection) -> str:
    """A database with the first tables and one customer who waits for a consultant."""
    _ = admin.execute(sql.SQL("create database {}").format(sql.Identifier(name)))
    dsn = f"{Settings().postgres_dsn.get_secret_value().rsplit('/', 1)[0]}/{name}"
    with psycopg.connect(dsn, autocommit=True) as db:
        _ = db.execute(TABLES, prepare=False)
        someone = uuid.uuid4()
        _ = db.execute("insert into conversations values (%s, 'PZU', 'pl')", (someone,))
        _ = db.execute(
            "insert into hand_offs values (%s, 'r', 'w', 's', null, null, '{}', '{}')", (someone,)
        )
    with PostgresSaver.from_conn_string(dsn) as saver:
        saver.setup()
    return dsn


def columns(dsn: str, table: str) -> list[str]:
    query = "select column_name from information_schema.columns where table_name = %s"
    with psycopg.connect(dsn) as db:
        return [cast(str, row[0]) for row in db.execute(query, (table,))]


def topics(dsn: str) -> list[str]:
    if "topic" not in columns(dsn, "hand_offs"):
        return ["no column"]
    with psycopg.connect(dsn) as db:
        return [cast(str, row[0]) for row in db.execute("select topic from hand_offs")]


def tried(way: Way, new: Callable[[], str]) -> list[str]:
    cells: list[str] = []
    with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
        dsn = new()
        code, last = ended(start(way(Path(one), dsn, [TABLES, WITH_VIEW])))
        cells.append(f"{topics(dsn)}" if code == 0 else last)
        cells.append("yes" if "topic" in columns(dsn, "for_consultant") else "no")
        dsn = new()
        command = way(Path(two), dsn, [TABLES, WITH_VIEW])
        both = [ended(process) for process in [start(command), start(command)]]
        cells.append("; ".join("ok" if code == 0 else last[:90] for code, last in both))
    if way is alembic_with_models:
        return [*cells, "not tried: Alembic writes the step"]
    with tempfile.TemporaryDirectory() as three:
        dsn = new()
        code, _ = ended(start(way(Path(three), dsn, [TABLES, BROKEN])))
        left = "half" in columns(dsn, "hand_offs")
        cells.append(f"exit code {code}, {'half a change left' if left else 'nothing left'}")
    return cells


def dropped_without_a_filter(dsn: str) -> list[str]:
    """The tables that Alembic would drop, because no model describes them."""
    with tempfile.TemporaryDirectory() as folder:
        _ = alembic_with_models(Path(folder), dsn, [TABLES, ""], every=True)
        step = (Path(folder) / "migrations" / "versions").glob("*001*.py")
        return re.findall(r"op\.drop_table\('(\w+)'\)", next(step).read_text(encoding="utf-8"))


def main() -> int:
    whole = Settings().postgres_dsn.get_secret_value()
    made: list[str] = []
    with psycopg.connect(whole, autocommit=True) as admin:

        def new() -> str:
            made.append(f"try_{uuid.uuid4().hex}")
            return with_rows(made[-1], admin)

        try:
            dsn = new()
            with psycopg.connect(dsn, autocommit=True) as db:
                _ = db.execute(ADD)
                try:
                    _ = db.execute(TABLES, prepare=False)
                    print("the first tables again after a new column: ok")
                except psycopg.Error as error:
                    print(f"the first tables again after a new column: {error}".split("\n")[0])
            print(
                "| Way | the old row has | the view shows it | two at once | a step that breaks |"
            )
            print("|---|---|---|---|---|")
            for name, way in WAYS.items():
                print(f"| {name} | {' | '.join(tried(way, new))} |")
            print(
                f"Models without a filter would drop: {', '.join(dropped_without_a_filter(new()))}"
            )
        finally:
            for name in made:
                drop = sql.SQL("drop database if exists {} with (force)")
                _ = admin.execute(drop.format(sql.Identifier(name)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
