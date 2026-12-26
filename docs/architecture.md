# Architecture

## Target flow

Solid boxes exist today; dashed ones are milestones in [`spec.md`](spec.md).

```mermaid
flowchart LR
  subgraph ingest [Ingest, offline]
    PDF[OWU PDFs] -.-> DOC[Docling: JSON] -.-> CH[chunkers] -.-> IDX[(Qdrant: dense + sparse)]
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
  classDef planned stroke-dasharray: 5 5
  class PDF,DOC,CH,IDX,Q,G,A,R,L,ANS planned
```

## Modules today

| Module | Owns | Does not own |
|---|---|---|
| `konsultant_ai.api` | The app factory, lifespan (clients open and close), routes, status codes | What "healthy" means |
| `konsultant_ai.health` | The probes and the readiness runner: concurrency, deadlines, the report | HTTP |
| `konsultant_ai.retrieval` | The three chunkers, the embedding models, vectors on disk, search by similarity (M2) | Whether the results are good: that is `evaluation` |
| `konsultant_ai.corpus` | The source list, hash-checked downloads, Docling conversion in a subprocess, text per page, headings and paragraphs in reading order | Chunking and search |
| `konsultant_ai.evaluation` | The golden set (M1), ranking metrics and the comparison table (M2), the judge (from M6) | How the search works |
| `konsultant_ai.config` | Every setting and its default; secrets as `SecretStr`; reads `.env` when present | Where the deployment puts its secrets |

## Layer rules

- Imports go down only: `api` → `health` | `evaluation` → `retrieval` → `corpus` → `config`; siblings
  on one layer do not import each other. The evaluation runs the retrieval it scores, and the golden
  set points at corpus documents, so `evaluation` sits above both. import-linter checks it in
  `make lint`.
- A new package gets its place in the `layers` contract in `pyproject.toml` in the same commit.
- Network clients are created once, in the lifespan, and passed in; nothing opens a client per call
  except where a decision record says why (the Postgres probe:
  [0003](decisions/0003-health-checks.md)).
- Request paths are `async def` with async clients; ruff's `ASYNC` rules flag blocking calls.

## Where new code goes

- A route: `api/<area>.py` as a router factory that takes its dependencies; registered in `api/app.py`.
- A dependency check: a class with `name` and `async def check()` in `health/probes.py`, wired in the
  lifespan, with a unit test through the runner and an integration test against the real service.
- Corpus (M1): `data/sources.toml` (URLs and SHA-256, committed), `src/konsultant_ai/corpus/` (download
  and Docling conversion), `data/raw/` and `data/converted/` (git-ignored), a `make corpus` target.
- Golden set and evaluation: `eval/` from M1 (`eval/golden.jsonl`, `eval/README.md` with how it was
  made); evaluation code (M6) in `src/konsultant_ai/evaluation/`.
- Retrieval, agent, guardrails (M2–M7): one package each under `src/konsultant_ai/`, below `api` in the
  layers contract; experiments that are not product code go under `experiments/`, outside the package.
- A new dependency goes in the main group when product code imports it, in `dev` otherwise; heavy
  experiment-only libraries get their own dependency group.
