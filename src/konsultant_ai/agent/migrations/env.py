"""Alembic runs this file for every command: it opens the database and runs the steps (0030)."""

from typing import cast

import psycopg
from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from konsultant_ai.config import Settings

LOCK = 30  # any number: every copy of the program asks Postgres for the same one
# A step that waits for a table makes every customer behind it wait too.
GIVE_UP = "1s"


def dsn() -> str:
    """`upgrade` of this package says which database; a command in the terminal takes ours."""
    given = cast(str | None, context.config.attributes.get("dsn"))
    return given or Settings().postgres_dsn.get_secret_value()


# The address goes to psycopg as it is, because SQLAlchemy does not read its options.
engine = create_engine(
    "postgresql+psycopg://", creator=lambda: psycopg.connect(dsn()), poolclass=NullPool
)
with engine.connect() as connection:
    context.configure(connection=connection)
    with context.begin_transaction():
        # Two copies that start together: the second waits, and then finds nothing to do.
        connection.exec_driver_sql(f"select pg_advisory_xact_lock({LOCK})")
        connection.exec_driver_sql(f"set local lock_timeout = '{GIVE_UP}'")
        context.run_migrations()
