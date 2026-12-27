# konsultant-ai

A first-line customer-service assistant for motor insurance, in Polish, built milestone by milestone.
Its goal: answer questions about third-party liability (OC), own-damage (AC) and assistance cover in
plain sentences, **only from** the insurer's public general terms of insurance (OWU) and with the
source under every answer, and otherwise hand the case to a human consultant with a structured
summary. Every claim about quality, cost and latency will be a number from a script in this repo.

> **Status:** M0–M2 are done: the service skeleton with its quality gates, a corpus of six public
> documents, 96 test questions, and three embedding models compared on three ways of cutting the text.
> The best pair has the answer in its first 5 chunks for 62 of 81 questions. M3 is under way: tables are
> in the chunks and the words for a keyword search are ready; hybrid search and a reranker come next. It
> does not answer customers yet: that is M4 and M5.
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

- **Retrieval measured before it is built into a service.** Six public documents, each refused if its
  hash changed; 81 questions with the exact quote that answers them and 15 that nothing answers;
  `make compare` scores every model and chunker on them ([results](#embedding-models-and-chunking-m2)).
- **Tables a search can use.** Each row is one line with its column names, placed under the sentence that
  announces it. The six questions about tables went from no answer to the first place. One insurer's
  table has its variant names moved by a column, which would have promised a 650 km tow to the wrong
  customers; it is left out, with the reason ([decision 0012](docs/decisions/0012-tables-in-chunks.md)).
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
    PDF[OWU PDFs] --> DOC[Docling] --> CH[3 chunkers] -.-> IDX[(index in Qdrant<br/>dense + sparse)]
  end
  CH --> CMP[make compare<br/>3 models x 3 chunkers]
  GOLD[96 test questions] --> CMP
  Q[customer question] -.-> G[guardrails<br/>PII · injection · safety] -.-> A[LangGraph agent]
  A -.-> R[hybrid search<br/>+ reranker] -.-> IDX
  A -.-> L[LiteLLM<br/>Claude · Bielik] -.-> ANS[answer with citation<br/>or hand-off]
  A -.-> T[Langfuse traces]
  API[FastAPI app] --> H[readiness probes] --> QD[(Qdrant)]
  H --> RD[(Redis)]
  H --> PG[(Postgres)]
  classDef planned stroke-dasharray: 5 5
  class IDX,Q,G,A,R,L,ANS,T planned
```

| Part | Owns | State |
|---|---|---|
| `konsultant_ai.api` | FastAPI app, lifespan, routes | built |
| `konsultant_ai.health` | Readiness: concurrent probes, a deadline each | built |
| `konsultant_ai.corpus` | Source list, hash-checked downloads, Docling conversion, text and tables in reading order | built |
| `konsultant_ai.retrieval` | Chunkers, embedding models, vectors on disk, Polish word forms for BM25 | built; hybrid search and reranking in M3 |
| `konsultant_ai.evaluation` | Test questions, ranking metrics, the comparison | built; LLM judge and CI regression gate in M6 |
| Answering and agent (M4–M5) | SSE answers, LiteLLM, LangGraph, hand-off | planned |
| Guardrails for customer messages (M7) | Presidio, injection and safety classifiers | planned |

Layers are enforced with import-linter; [`docs/architecture.md`](docs/architecture.md) says where new
code goes.

## Results

What the milestones in [`docs/spec.md`](docs/spec.md) measure, each result with its command and
date. From M4, quality is reported with time to first token, p95 latency and cost.

| Question | Milestone | Result |
|---|---|---|
| Which embedding model and chunking work best on Polish policy terms? | M2 | cut by heading; `bge-m3` and `multilingual-e5-large` tie (62 and 58 of 81), table below |
| How much do BM25 (with and without lemmatisation), hybrid search and a reranker add? | M3 | not measured yet |
| Does the hand-off summary spare the consultant a question back to the customer? | M5 | not measured yet |
| How often does it answer one of 15 questions the terms do not cover? The right answer is a hand-off. | M6 | not measured yet |
| Do PII masking and injection classifiers hold on Polish data and attacks, also inside retrieved documents? | M7 | not measured yet |
| Bielik 11B in bf16, FP8 and NVFP4: memory, latency, quality | M9 | not measured yet |

### Embedding models and chunking (M2)

<!-- make compare: start -->

`make compare`, 2026-12-27:

| Model | Cut | Chunks | recall@5 | MRR@5 | nDCG@5 | Polish | English | OC statute | AC, assistance | in the first 50 |
|---|---|---|---|---|---|---|---|---|---|---|
| multilingual-e5-large | by size | 507 | 0.65 (53 of 81) | 0.48 | 0.52 | 42 of 66 | 11 of 15 | 5 of 15 | 48 of 66 | 73 of 81 |
| multilingual-e5-large | by paragraph | 515 | 0.69 (56 of 81) | 0.50 | 0.55 | 45 of 66 | 11 of 15 | 7 of 15 | 49 of 66 | 79 of 81 |
| multilingual-e5-large | by heading | 623 | 0.72 (58 of 81) | 0.52 | 0.57 | 47 of 66 | 11 of 15 | 5 of 15 | 53 of 66 | 79 of 81 |
| bge-m3 | by size | 507 | 0.64 (52 of 81) | 0.47 | 0.51 | 43 of 66 | 9 of 15 | 5 of 15 | 47 of 66 | 76 of 81 |
| bge-m3 | by paragraph | 515 | 0.67 (54 of 81) | 0.50 | 0.54 | 45 of 66 | 9 of 15 | 4 of 15 | 50 of 66 | 77 of 81 |
| bge-m3 | by heading | 623 | 0.77 (62 of 81) | 0.57 | 0.62 | 50 of 66 | 12 of 15 | 5 of 15 | 57 of 66 | 78 of 81 |
| Qwen3-Embedding-0.6B | by size | 507 | 0.56 (45 of 81) | 0.33 | 0.39 | 38 of 66 | 7 of 15 | 4 of 15 | 41 of 66 | 72 of 81 |
| Qwen3-Embedding-0.6B | by paragraph | 515 | 0.59 (48 of 81) | 0.37 | 0.43 | 39 of 66 | 9 of 15 | 5 of 15 | 43 of 66 | 73 of 81 |
| Qwen3-Embedding-0.6B | by heading | 623 | 0.60 (49 of 81) | 0.38 | 0.43 | 39 of 66 | 10 of 15 | 4 of 15 | 45 of 66 | 77 of 81 |

<!-- make compare: end -->

recall@5 counts the questions whose whole quote from the policy terms is in one of the first 5 chunks,
searched in the documents of the customer's insurer and in the OC statute; the 15 questions about the
statute name no insurer, so they search all six documents. A chunk has at most 450 tokens and repeats up to
90 of the previous one ([decision 0010](docs/decisions/0010-chunking.md)). A difference of one or two
questions is a tie, and no questions are held out: the table compares variants, it does not promise
the same accuracy on new questions. The two best models are a tie too: only `bge-m3` finds 10 answers and
only `multilingual-e5-large` 6, which happens by chance with p = 0.45 (sign test).

What it says about the next step (M3), for `bge-m3` cut by heading: it finds 57 of 66 answers in the
insurers' terms and only 5 of 15 in the statute, and 78 of 81 are in the first 50 chunks, which is
the most a reranker of 50 candidates can reach.

## How it is kept correct

| Net | What it pins | Tests (2026-12-27) |
|---|---|---|
| Unit | readiness: deadlines, cancellation, no error text leaks; downloads refused on a changed hash; chunkers: size limit, overlap, no lost word; tables: column names, merged cells, their place in the text; Polish word forms; the rules of the test questions; ranking metrics by hand and against scikit-learn; the whole comparison on three tiny documents; the drafting script spends only when told, and on the right request | 164 |
| Guardrails | the agent hook, git hooks, audit clock, docs check, agent settings: refused and allowed cases | 282 |
| Integration | each real client (Qdrant, Redis, Postgres) answers and yields to the event loop | 5 |
| Corpus | on the real documents, locally: every quote on its page and whole in a chunk, no chunk over 450 tokens, every table under the sentence that announces it, the real Polish model | 10 |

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
the hook and the deny rules are Claude Code features, active in a session started in this folder:

- [`CLAUDE.md`](CLAUDE.md): a map of at most 100 lines (checked) with eleven rules: spec first, never guess,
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
import-linter · pytest · scikit-learn (to check the metrics) — Docling · sentence-transformers ·
tokenizers · spaCy — Qdrant 1.20.2 · Redis 8.12.2 · Postgres 18.7 in Docker Compose · GitHub Actions.
Planned: LangGraph, LiteLLM, Langfuse, Presidio, vLLM.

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

```sh
make corpus             # download the six documents and convert them with Docling
make compare            # score 3 models x 3 chunkers; the first run downloads several GB of models
make lemma-model        # the Polish spaCy model, 27 MB, GPL-3.0 (see License)
uv run --group lemmas pytest -m corpus # quotes, chunks, tables and word forms, for real
```

Copy `.env.example` to `.env` for API keys; it says which milestone needs which key.

## Where to read next

- [`docs/spec.md`](docs/spec.md): the product, the non-goals and each milestone's acceptance criteria.
- [`docs/status.md`](docs/status.md): what is done, with the evidence.
- [`docs/contributing.md`](docs/contributing.md): the workflow and every guardrail in one table.

## Data

The policy terms (OWU) are public documents of their insurers, not part of this project. They are
never committed: `data/raw/` is ignored and refused by the pre-commit hook. The repo keeps each
document's URL and SHA-256 in `data/sources.toml` (`make corpus` downloads them), and the test
questions quote the short passages that answer them. Customer data in tests is synthetic.

## License

The code is MIT-licensed ([`LICENSE`](LICENSE)). The policy documents it reads are not part of
the repository and keep their own terms (see Data above). The Polish spaCy model is GPL-3.0: it is not
in the repository, `make lemma-model` downloads it from its publisher together with its license
([decision 0013](docs/decisions/0013-polish-word-forms.md)).
