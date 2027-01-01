# 0030 Changing the tables: Alembic, and SQL by hand where it has no function

## Status

Proposed (2027-01-01). The owner decides, because it adds a dependency. The mark was not written before the first run: the experiment shows what each
way does, and the reasons below choose. The fifth way had its rule first.

## Context

`make tables` runs `create table if not exists`. A database that already has the tables never gets a new column, and the same command then fails:
the view `for_consultant` lists every column of `hand_offs`, and Postgres refuses to rename a column of a view (`cannot change name of view column
"originals" to "topic"`). The tables of LangGraph in the same database have their own numbered changes and are not touched here.

How others do it, read on 2027-01-01:

- [Dify](https://github.com/langgenius/dify/tree/main/api/migrations), [Open WebUI](https://github.com/open-webui/open-webui/tree/main/backend/open_webui/migrations)
  and the [full-stack template of FastAPI](https://github.com/fastapi/full-stack-fastapi-template/tree/master/backend/app/alembic) use Alembic.
- How their steps are written, counted on the same day in these three and in [Airflow](https://github.com/apache/airflow), [Superset](https://github.com/apache/superset)
  and [MLflow](https://github.com/mlflow/mlflow): of 1033 steps 772 call the functions of Alembic such as `op.add_column` (128 of them with some SQL
  beside), and 37 are SQL alone. The other 224 do neither, most of them in Superset. The count looks for `op.<function>(` and `.execute(` in the files
  of the default branches.
- LangGraph keeps a list of SQL commands for its checkpoints, and the place on the list is the version. It takes no lock and has no transaction
  around a step; the loop in the experiment has both.
- [Alembic](https://github.com/sqlalchemy/alembic) 1.20.1: 256 million downloads a month, 4523 stars, MIT. It brings SQLAlchemy, Mako and typing-extensions.

## Evidence

`experiments/new_column.py`, 2027-01-01, Postgres 18.7. A database with today's tables and one hand-off gets a column `topic`.

| Way | the old row has | the view shows it | two at once | a step that breaks |
|---|---|---|---|---|
| numbered SQL, a loop of our own | other | yes | both end well | nothing left |
| Alembic, SQL by hand | other | yes | one fails | nothing left |
| Alembic, SQL by hand, with a lock | other | yes | both end well | nothing left |
| **Alembic, its own functions, with a lock** | other | yes | both end well | nothing left |
| Alembic, SQLAlchemy models | other | no | one fails | not tried: Alembic writes the step |

"Two at once" is two copies of the service that start together. The lock is one line in `env.py` (`pg_advisory_xact_lock`).

**A fifth way, written down before it ran:** Alembic with its own functions (`op.add_column`), SQL by hand only for the view, and the same lock.
It takes the place of SQL by hand when all four columns read the same as for SQL by hand with a lock. They do.

## Decision

Alembic with its own functions, SQL by hand for what they do not cover (the view, and a change of the rows), and the lock. The first step is today's
`TABLES`, so a new database and an old one go the same way.

## Alternatives

- **SQL by hand in every step:** the same result, and it was the first proposal. Only 37 of the 1033 steps above are written so.
- **SQLAlchemy models, and Alembic compares them with the database:** the change of the view was missing, so a consultant would not see the new column.
  Without a filter it would drop the eight tables that have no model, the four of LangGraph among them. The queries of the service are written for psycopg, so the models
  would describe the tables a second time.
- **Numbered SQL with a loop of our own:** it passed everything in about ten lines and needs no dependency. It is a tool that we would keep up
  ourselves, and nobody who joins knows it.

## Consequences

- One more dependency, and SQLAlchemy comes with it although the service does not import it.
- When it is accepted: `make tables` runs Alembic, and a test in `tests/integration/` adds a column to a database that has rows, as this
  experiment does. Neither exists yet.
- Nobody writes the step for us: without models Alembic cannot compare, so a person writes `op.add_column` and the view.
- SQL by hand is not protected by a library. Values still go in as parameters of psycopg, never into the text of a query.
