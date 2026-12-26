# konsultant-ai

A first-line customer-service assistant for motor insurance, in Polish, built milestone by milestone.
Its goal: answer questions about third-party liability (OC), own-damage (AC) and assistance cover
**only with a citation** from the insurer's public general terms of insurance (OWU), and otherwise
hand the case to a human consultant with a structured summary. Every claim about quality, cost and
latency will be a number from a script in this repo.

> **Status:** M0 (foundation) is built: the service skeleton with health checks, the quality gates and
> the guardrails for AI coding agents. Retrieval, the agent, evaluation and Polish guardrails are the
> next milestones; the results table below stays empty until they are measured.
> Progress: [`docs/status.md`](docs/status.md).

<table><tr>
<td><img src="docs/readme/health.svg" alt="Readiness: HTTP 200 with every service up, 503 naming Redis after it is stopped"></td>
<td><img src="docs/readme/guard.svg" alt="The Bash hook refusing a force push, a .env read and git add -A, and allowing a normal commit"></td>
</tr><tr>
<td align="center">Readiness against the real services: 200, then 503 naming the one that stopped</td>
<td align="center">The agent's Bash hook: refused with a reason the agent can act on, or allowed</td>
</tr></table>

Both are captured from the running system by [`tools/readme_media.py`](tools/readme_media.py)
(`make readme-media`, after `make up`); nothing in them is drawn by hand.

## In it today

- **Readiness that cannot hang.** Each dependency probe runs concurrently under its own deadline; a
  hanging or failing service gives 503 with its name and the exception type; the full reason goes to
  the server log with credentials masked (a driver error can carry a password). Liveness touches no
  dependency.
- **Quality gates in one command.** `make ci`: lint, types with warnings as errors, layer contracts,
  a docs check, an audit clock and the tests, each written to fail on the bug it guards
  ([below](#how-it-is-kept-correct)).
- **Guardrails for AI coding agents.** A Bash hook, git hooks and deny rules, tested on what they
  refuse and on what they must let through ([below](#built-with-ai-coding-agents-under-guardrails)).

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
| Retrieval (M1–M3) | Corpus, chunkers, embeddings, hybrid search, reranking | corpus, chunkers and embeddings built |
| Answering and agent (M4–M5) | SSE answers, LiteLLM, LangGraph, hand-off | planned |
| Evaluation and guardrails (M6–M7) | LLM judge, CI regression gate, Presidio, classifiers | planned |

Layers are enforced with import-linter; [`docs/architecture.md`](docs/architecture.md) says where new
code goes.

## Results

What the milestones in [`docs/spec.md`](docs/spec.md) will measure, each result with its command
and date. Quality is always reported with time to first token, p95 latency and cost.

| Question | Milestone | Result |
|---|---|---|
| Which embedding model and chunking work best on Polish policy terms (paragraph numbers, inflected forms)? | M2 | cut by heading; `bge-m3` and `multilingual-e5-large` tie (55 and 54 of 75), table below |
| How much do BM25 (with and without lemmatisation), hybrid search and a reranker add? | M3 | not measured yet |
| Does the hand-off summary spare the consultant a question back to the customer? | M5 | not measured yet |
| How often does it answer one of 15 questions the terms do not cover? The right answer is a hand-off. | M6 | not measured yet |
| Do PII masking and injection classifiers hold on Polish data and attacks, also inside retrieved documents? | M7 | not measured yet |
| Bielik 11B in bf16, FP8 and NVFP4: memory, latency, quality | M9 | not measured yet |

### Embedding models and chunking (M2)

<!-- make compare: start -->

`make compare`, 2026-12-26:

| Model | Cut | Chunks | recall@5 | MRR@5 | nDCG@5 | Polish | English |
|---|---|---|---|---|---|---|---|
| multilingual-e5-large | by size | 503 | 0.63 (47 of 75) | 0.45 | 0.50 | 37 of 60 | 10 of 15 |
| multilingual-e5-large | by paragraph | 511 | 0.68 (51 of 75) | 0.45 | 0.51 | 40 of 60 | 11 of 15 |
| multilingual-e5-large | by heading | 619 | 0.72 (54 of 75) | 0.50 | 0.56 | 42 of 60 | 12 of 15 |
| bge-m3 | by size | 503 | 0.60 (45 of 75) | 0.45 | 0.49 | 37 of 60 | 8 of 15 |
| bge-m3 | by paragraph | 511 | 0.65 (49 of 75) | 0.48 | 0.52 | 40 of 60 | 9 of 15 |
| bge-m3 | by heading | 619 | 0.73 (55 of 75) | 0.55 | 0.59 | 43 of 60 | 12 of 15 |
| Qwen3-Embedding-0.6B | by size | 503 | 0.53 (40 of 75) | 0.32 | 0.38 | 32 of 60 | 8 of 15 |
| Qwen3-Embedding-0.6B | by paragraph | 511 | 0.57 (43 of 75) | 0.36 | 0.41 | 34 of 60 | 9 of 15 |
| Qwen3-Embedding-0.6B | by heading | 619 | 0.59 (44 of 75) | 0.36 | 0.42 | 34 of 60 | 10 of 15 |

<!-- make compare: end -->

recall@5 counts the questions whose whole quote from the policy terms is in one of the first 5 chunks,
searched in the documents of the customer's insurer. A chunk has at most 450 tokens and repeats up to
90 of the previous one ([decision 0010](docs/decisions/0010-chunking.md)). A difference of one or two
questions is a tie. The 20 questions that `bge-m3` misses are the work of M3.

## How it is kept correct

| Net | What it pins | Tests (2026-12-26) |
|---|---|---|
| Unit | readiness rules: deadlines (from settings), concurrency, cancellation, no error text leaks (logged server-side with credentials masked), HTTP codes, a dependency that answers "not ready", client cleanup; corpus downloads refused on a changed hash, text kept per page; three chunkers: size limit, overlap, no lost word, sections kept apart; vectors saved once, ranked by similarity; a question scored by hand; golden-set rules (evidence, counts, quote on its page, insurer scope) and the committed set; recall@k, reciprocal rank and nDCG@k on hand-computed cases and against scikit-learn | 89 |
| Guardrails | the agent hook, git hooks, audit clock, docs check, agent settings: refused and allowed cases | 265 |
| Integration | each real client (Qdrant, Redis, Postgres) answers and yields to the event loop | 5 |

Counted with `uv run pytest --collect-only -q -m "integration or not integration" tests/<folder>`;
`make docs-check` fails when a number here differs from that count.

- **`make ci` is the gate before every commit:** ruff (with `ASYNC` rules against blocking calls in
  async code), formatting, basedpyright with warnings as errors, import-linter layers, the docs check,
  the audit clock and the tests. pytest turns any warning into a failure and stops any test after 30 s.
- **A GitHub Actions workflow** runs the same checks, then the integration tests against
  `compose.yaml`, with actions pinned to commits. First run on GitHub, 2026-12-21: both jobs green.
- **A test earns its place by failing on the bug it guards** ([`docs/testing.md`](docs/testing.md)).

## Built with AI coding agents, under guardrails

The repository is set up for Claude Code; other agents get the same map through `AGENTS.md`, while
the hook and the deny rules are Claude Code features:

- [`CLAUDE.md`](CLAUDE.md): a map under 100 lines (checked) with eleven rules: spec first, never guess,
  results are measurements, tests with every change, async all the way, secrets stay in `.env`,
  and what to do when a guard says no.
- **Guardrails that block, each tested:** a `PreToolUse` hook refuses staging everything, force
  pushes, skipped or moved git hooks and reading `.env`, also behind a path, a wrapper, `bash -c` or
  a git option prefix. It asks before paid GPU time and before git commands that throw work away.
  Git hooks refuse secrets, big files and AI attribution lines. Every bypass and false alarm found
  by three independent reviews is a test case; what the guard still misses is listed, and pinned by
  a test, in [decision 0005](docs/decisions/0005-agent-guardrails.md). Example:
  `timeout 60 git push --force origin main` → exit 2, "rewrites or deletes pushed history; push a
  new commit instead".
- **Decisions with evidence:** [`docs/decisions/`](docs/decisions/README.md), one record per choice,
  with what was measured or read.
- **A periodic audit on a clock:** `make ci` fails after 20 commits without a new report in
  [`docs/audits/`](docs/audits/README.md).
- **Self-improvement:** mistakes go to [`docs/lessons.md`](docs/lessons.md); the second time, they become
  a test, a hook or a rule. Skills in `.claude/skills/`: `milestone`, `audit`, `wrapup`.

## Tech

Python 3.14 · FastAPI · Pydantic 2 · httpx · redis-py · psycopg 3 · uv · ruff · basedpyright ·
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

## License

The code is MIT-licensed ([`LICENSE`](LICENSE)). The policy documents it will read are not part of
the repository and keep their own terms (see Data above).
