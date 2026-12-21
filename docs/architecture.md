# Architecture

## Target flow

Solid boxes exist today; dashed ones are milestones in [`spec.md`](spec.md).

```mermaid
flowchart LR
  subgraph ingest [Ingest, offline]
    PDF[OWU PDFs] -.-> DOC[Docling: Markdown] -.-> CH[chunkers] -.-> IDX[(Qdrant: dense + sparse)]
  end
  subgraph serve [Serving]
    Q[question] -.-> G[guardrails: PII, injection, safety] -.-> A[LangGraph agent]
    A -.-> R[hybrid search + reranker] -.-> IDX
    A -.-> L[LiteLLM: Claude, Bielik] -.-> ANS[answer with citation or hand-off]
  end
  API[FastAPI app] --> H[health: probes, runner]
  H --> QD[(Qdrant)]
  H --> RD[(Redis)]
  H --> PG[(Postgres: agent checkpoints)]
```

## Modules today

| Module | Owns | Does not own |
|---|---|---|
| `konsultant_ai.api` | The app factory, lifespan (clients open and close), routes, status codes | What "healthy" means |
| `konsultant_ai.health` | The probes and the readiness runner: concurrency, deadlines, the report | HTTP |
| `konsultant_ai.config` | Every setting and its default; secrets as `SecretStr` | Reading `.env` outside development |

## Layer rules

- Imports go down only: `api` → `health` → `config`. import-linter checks it in `make lint`.
- A new package gets its place in the `layers` contract in `pyproject.toml` in the same commit.
- Network clients are created once, in the lifespan, and passed in; nothing opens a client per call
  except where a decision record says why (the Postgres probe:
  [0003](decisions/0003-health-checks.md)).
- Request paths are `async def` with async clients; ruff's `ASYNC` rules flag blocking calls.

## Where new code goes

- A route: `api/<area>.py` as a router factory that takes its dependencies; registered in `api/app.py`.
- A dependency check: a class with `name` and `async def check()` in `health/probes.py`, wired in the
  lifespan, with a unit test through the runner and an integration test against the real service.
- Retrieval, agent, evaluation (M1–M6): one package each under `src/konsultant_ai/`, below `api` in the
  layers contract; experiments that are not product code go under `experiments/`, outside the package.
