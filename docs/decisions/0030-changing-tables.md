# 0030 Changing the tables: Alembic, and SQL by hand where it has no function

## Status

Accepted (2027-01-01): the owner takes Alembic because it is the standard. The mark was not written before the first run: the experiment shows what each
way does, and the reasons below choose. The fifth way had its rule first.

## Context

Until 2027-01-01 `make tables` ran `create table if not exists`. A database that already had the tables never got a new column, and the same command then failed:
the view `for_consultant` lists every column of `hand_offs`, and Postgres refused to rename a column of a view (`cannot change name of view column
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

Alembic with its own functions, SQL by hand for what they do not cover (the view, and a change of the rows), and the lock. The steps are in
`src/konsultant_ai/agent/migrations/`. The first one is the SQL of M7 as it was, with `if not exists`, so a new database and an old one go the same way.
`make tables` runs the steps that a database has not had yet, all of them or none.

Alembic keeps what it is doing in variables of its module. `make compare-agent` gives tables to several conversations at once in one process, and
there two of them mixed and hung, so `upgrade` in `agent/store.py` lets in one at a time.

**A step gives up after one second of waiting for a table** (`lock_timeout` in `env.py`) and leaves nothing behind; then `make tables` is run again. Without
that limit a step that changes `hand_offs` waits for the customer who is being answered, and everybody else waits behind the step: the customer who asked for
a person got none, and the next one got an error (found by an audit on 2027-01-01, 2 of 2 tries). Others limit it too, read on the same day:
[Squawk](https://github.com/sbdchd/squawk/blob/master/docs/docs/safe_migrations.md) says one second for example and to try again,
[GitLab](https://docs.gitlab.com/development/migration_style_guide/) tries up to 50 times by itself.

**LangGraph makes its tables without a lock,** so two `make tables` at once on an empty database broke. `create_tables` lets in one at a time for
each schema. One for the whole database made `make compare-agent`, where every conversation has a schema, almost twice as slow (36 s against 21 s).

`tests/integration/test_migrations.py` has the four columns of the table above, and a database from before Alembic.

## Alternatives

- **SQL by hand in every step:** the same result, and it was the first proposal. Only 37 of the 1033 steps above are written so.
- **SQLAlchemy models, and Alembic compares them with the database:** the change of the view was missing, so a consultant would not see the new column.
  Without a filter it would drop the eight tables that have no model, the four of LangGraph among them. The queries of the service are written for psycopg, so the models
  would describe the tables a second time.
- **Numbered SQL with a loop of our own:** it passed everything in about ten lines and needs no dependency. It is a tool that we would keep up
  ourselves, and nobody who joins knows it.

## Consequences

- One more dependency, and SQLAlchemy comes with it: the service loads it at start and makes no query with it.
- While many customers are being answered a step may have to be run several times: it does not try again by itself.
- A step with `autocommit_block()`, the way of Alembic to build an index `concurrently`, loses the limit, the lock and "all or none" from there on. No step
  does it today; the first one that does sets `lock_timeout` again.
- A step can add a column while the service runs, so its queries name their columns: a `select *` broke every check of a policy until a restart. A test adds a column to every table.
- There is no way back: a step has no `downgrade`. A mistake is corrected by the next step.
- Nobody writes the step for us: without models Alembic cannot compare, so a person writes `op.add_column` and the view.
- SQL by hand is not protected by a library. Values still go in as parameters of psycopg, never into the text of a query.
