# 0030 Changing the tables: Alembic that runs SQL written by hand

## Status

Proposed (2027-01-01). The owner decides, because it adds a dependency. The mark was not written before the run: the experiment shows what each
way does, and the reasons below choose.

## Context

`make tables` runs `create table if not exists`. A database that already has the tables never gets a new column, and the same command then fails:
the view `for_consultant` lists every column of `hand_offs`, and Postgres refuses to rename a column of a view (`cannot change name of view column
"originals" to "topic"`). The tables of LangGraph in the same database have their own numbered changes and are not touched here.

How others do it, read on 2027-01-01:

- [Dify](https://github.com/langgenius/dify/tree/main/api/migrations), [Open WebUI](https://github.com/open-webui/open-webui/tree/main/backend/open_webui/migrations)
  and the [full-stack template of FastAPI](https://github.com/fastapi/full-stack-fastapi-template/tree/master/backend/app/alembic) use Alembic.
- LangGraph keeps a list of SQL commands for its checkpoints, and the place on the list is the version. It takes no lock and has no transaction
  around a step; the loop in the experiment has both.
- [Alembic](https://github.com/sqlalchemy/alembic) 1.20.1: 256 million downloads a month, 4523 stars, MIT. It brings SQLAlchemy, Mako and typing-extensions.

## Evidence

`experiments/new_column.py`, one run on 2027-01-01, Postgres 18.7. A database with today's tables and one hand-off gets a column `topic`.

| Way | the old row has | the view shows it | two at once | a step that breaks |
|---|---|---|---|---|
| numbered SQL, a loop of our own | other | yes | both end well | nothing left |
| Alembic, SQL by hand | other | yes | one fails | nothing left |
| **Alembic, SQL by hand, with a lock** | other | yes | both end well | nothing left |
| Alembic, SQLAlchemy models | other | no | one fails | not tried: Alembic writes the step |

"Two at once" is two copies of the service that start together. The lock is one line in `env.py` (`pg_advisory_xact_lock`).

**A fifth way, written down before it ran:** Alembic with its own functions (`op.add_column`), SQL by hand only for the view, and the same lock.
It takes the place of SQL by hand when all four columns read the same as in the row in bold.

## Decision

Alembic, with SQL written by hand in each step and the lock. The first step is today's `TABLES`, so a new database and an old one go the
same way.

## Alternatives

- **SQLAlchemy models, and Alembic compares them with the database:** the change of the view was missing, so a consultant would not see the new column.
  Without a filter it would drop the eight tables that have no model, the four of LangGraph among them. The queries of the service are written for psycopg, so the models
  would describe the tables a second time.
- **Numbered SQL with a loop of our own:** it passed everything in about ten lines and needs no dependency. It is a tool that we would keep up
  ourselves, and nobody who joins knows it.

## Consequences

- One more dependency, and SQLAlchemy comes with it although the service does not import it.
- When it is accepted: `make tables` runs Alembic, and a test in `tests/integration/` adds a column to a database that has rows, as this
  experiment does. Neither exists yet.
- SQL by hand is not protected by a library. Values still go in as parameters of psycopg, never into the text of a query.
