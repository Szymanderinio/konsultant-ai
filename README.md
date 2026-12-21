# konsultant-ai

A first-line customer-service assistant for motor insurance, in Polish, built milestone by milestone.
Its goal: answer questions about OC, AC and assistance cover **only with a citation** from the
insurer's public policy terms (OWU), and otherwise hand the case to a human consultant with a
structured summary. Every claim about quality, cost and latency will be a number from a script in
this repo.

> **Status:** M0 (foundation) is built: the service skeleton with health checks, the quality gates and
> the guardrails for AI coding agents. Retrieval, the agent, evaluation and Polish guardrails are the
> next milestones; the results table below stays empty until they are measured.
> Progress: [`docs/status.md`](docs/status.md).

```console
$ curl -s localhost:8000/health/ready            # all three services up: HTTP 200
{"status":"ok","probes":[{"name":"qdrant","status":"ok","latency_ms":21.7,"error":null},
 {"name":"redis","status":"ok","latency_ms":21.5,"error":null},
 {"name":"postgres","status":"ok","latency_ms":27.8,"error":null}]}

$ docker compose stop redis && curl -s localhost:8000/health/ready   # HTTP 503, the cause named
{"status":"degraded","probes":[{"name":"qdrant","status":"ok","latency_ms":31.3,"error":null},
 {"name":"redis","status":"down","latency_ms":5.5,"error":"ConnectionError"},
 {"name":"postgres","status":"ok","latency_ms":52.7,"error":null}]}

# an agent tries to force-push behind a wrapper; the Bash hook refuses with exit 2:
Blocked by tools/hooks/bash_guard.py: `timeout 60 git push --force origin main` rewrites or
deletes pushed history; push a new commit instead.
```

Captured on 2026-12-21 against `make up` (line breaks added in the JSON).

## In it today

- **Readiness that cannot hang.** Each dependency probe runs concurrently under its own deadline; a
  hanging or failing service gives 503 with its name and the exception type, never its message (a
  driver error can carry a password). Liveness touches no dependency.
- **Quality gates in one command.** `make ci`: lint, types with warnings as errors, layer contracts,
  a docs check, an audit clock and 255 tests (plus 5 against the real services), each written to
  fail on the bug it guards ([below](#how-it-is-kept-correct)).
- **Guardrails for AI coding agents.** A Bash hook, git hooks and deny rules, tested on what they
  refuse and on what they must let through ([below](#built-with-ai-coding-agents-under-guardrails)).

## What it will show

- **No answer without a source.** 15 questions the policy terms do not answer measure hallucination;
  the right answer to them is a hand-off.
- **Polish in retrieval, measured.** BM25 with and without lemmatisation, sparse vectors from bge-m3,
  dense models side by side, on questions with paragraph numbers and inflected forms.
- **A hand-off a consultant can use.** A structured summary, scored on whether the consultant would
  have to ask the customer again.
- **Cost and latency next to quality.** Time to first token, p95 and cost per conversation in every
  results table.
- **Guardrails in Polish.** Presidio with Polish identifiers, prompt-injection classifiers tested on
  Polish attacks (in questions and inside retrieved documents), content safety with Bielik Guard.

## Architecture

The target design; dashed boxes and arrows are planned, solid ones are built.

```mermaid
flowchart LR
  subgraph ingest [Ingest, offline]
    PDF[OWU PDFs] -.-> DOC[Docling] -.-> CH[3 chunkers] -.-> IDX[(Qdrant<br/>dense + sparse)]
  end
  Q[customer question] -.-> G[guardrails<br/>PII · injection · safety] -.-> A[LangGraph agent]
  A -.-> R[hybrid search<br/>+ reranker] -.-> IDX
  A -.-> L[LiteLLM<br/>Claude · Bielik] -.-> ANS[answer with citation<br/>or hand-off]
  A -.-> T[Langfuse traces]
  API[FastAPI app] --> H[readiness probes] --> IDX
  H --> RD[(Redis)]
  H --> PG[(Postgres)]
  classDef planned stroke-dasharray: 5 5
  class PDF,DOC,CH,Q,G,A,R,L,ANS,T planned
```

| Part | Owns | State |
|---|---|---|
| `konsultant_ai.api` | FastAPI app, lifespan, routes | built |
| `konsultant_ai.health` | Readiness: concurrent probes, a deadline each | built |
| Retrieval (M1–M3) | Corpus, chunkers, embeddings, hybrid search, reranking | planned |
| Answering and agent (M4–M5) | SSE answers, LiteLLM, LangGraph, hand-off | planned |
| Evaluation and guardrails (M6–M7) | LLM judge, CI regression gate, Presidio, classifiers | planned |

Layers are enforced with import-linter; [`docs/architecture.md`](docs/architecture.md) says where new
code goes.

## Results

Filled in by the milestones in [`docs/spec.md`](docs/spec.md), each with its command and date.

| Question | Milestone | Result |
|---|---|---|
| Which embedding model and chunking work best on Polish policy terms? | M2 | not measured yet |
| How much do hybrid search and a reranker add, and what do they cost in latency? | M3 | not measured yet |
| How often does the assistant answer a question the terms do not cover? | M6 | not measured yet |
| Which injection classifier works on Polish attacks? | M7 | not measured yet |
| Bielik 11B in bf16, FP8 and NVFP4: memory, latency, quality | M9 | not measured yet |

## How it is kept correct

| Net | What it pins | Tests (2026-12-21) |
|---|---|---|
| Unit | readiness rules: deadlines (from settings), concurrency, cancellation, no error text leaks, HTTP codes, a dependency that answers "not ready", client cleanup | 19 |
| Guardrails | the agent hook, git hooks, audit clock, docs check: refused and allowed cases | 236 |
| Integration | each real client (Qdrant, Redis, Postgres) answers and yields to the event loop | 5 |

Counted with `uv run pytest --collect-only -q -m "integration or not integration" tests/<folder>`.

- **`make ci` is the gate before every commit:** ruff (with `ASYNC` rules against blocking calls in
  async code), formatting, basedpyright with warnings as errors, import-linter layers, the docs check,
  the audit clock and the tests. pytest turns any warning into a failure and stops any test after 30 s.
- **A GitHub Actions workflow** runs the same checks, then the integration tests against
  `compose.yaml`, with actions pinned to commits. It has not run on GitHub yet (the repository is not
  published).
- **A test earns its place by failing on the bug it guards** ([`docs/testing.md`](docs/testing.md)).

## Built with AI coding agents, under guardrails

The repository is set up for Claude Code; other agents get the same map through `AGENTS.md`, while
the hook and the deny rules are Claude Code features:

- [`CLAUDE.md`](CLAUDE.md): a map under 100 lines (checked) with eleven rules: spec first, never guess,
  results are measurements, tests with every change, async all the way, secrets stay in `.env`,
  and what to do when a guard says no.
- **Guardrails that block, each tested:** a `PreToolUse` hook refuses staging everything, force
  pushes, skipped or moved git hooks and reading `.env`, also behind a path, a wrapper, `bash -c`, a
  pipe into a shell or a git option prefix. It asks before `runpodctl` starts paid GPU time and before
  git commands that throw away work (`reset --hard`, `restore`, `checkout -- .`, `clean -f`). Git hooks refuse secrets, big files and AI attribution
  lines. The bypasses and false alarms found by two independent reviews are
  tests now; what the guards still miss is
  listed in [decision 0005](docs/decisions/0005-agent-guardrails.md).
- **Decisions with evidence:** [`docs/decisions/`](docs/decisions/README.md), one record per choice,
  with what was measured or read.
- **A periodic audit on a clock:** `make ci` fails after 20 commits without a new report in
  [`docs/audits/`](docs/audits/README.md).
- **Self-improvement:** mistakes go to [`docs/lessons.md`](docs/lessons.md); the second time, they become
  a test, a hook or a rule. Skills in `.claude/skills/`: `milestone`, `audit`, `wrapup`.

## Tech

Python 3.13 · FastAPI · Pydantic 2 · httpx · redis-py · psycopg 3 · uv · ruff · basedpyright ·
import-linter · pytest — Qdrant 1.20.2 · Redis 8.12.2 · Postgres 18.7 in Docker Compose · GitHub Actions.
Planned: Docling, sentence-transformers, LangGraph, LiteLLM, Langfuse, Presidio, vLLM.

## Run it

Needs [uv](https://docs.astral.sh/uv/), `make` and Docker.

```sh
make install          # Python env, dev tools, git hooks
make up               # Qdrant, Redis, Postgres (healthy before it returns)
make dev              # the API on :8000
curl localhost:8000/health/ready
```

```sh
make ci                 # everything a commit must pass
make test-integration   # against the running services
```

Copy `.env.example` to `.env` for API keys; it says which milestone needs which key.

## Where to read next

- [`docs/spec.md`](docs/spec.md): the product, the non-goals and each milestone's acceptance criteria.
- [`docs/status.md`](docs/status.md): what is done, with the evidence.
- [`docs/contributing.md`](docs/contributing.md): the workflow and every guardrail in one table.

## Data

The policy terms (OWU) are public documents of their insurers, not part of this project. They are
never committed: `data/raw/` is ignored and refused by the pre-commit hook. From M1 the repo keeps
each document's URL and SHA-256 in `data/sources.toml`, with a download script. Customer data in
tests is synthetic.
