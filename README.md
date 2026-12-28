# konsultant-ai

A first-line customer-service assistant for motor insurance, in Polish, built milestone by milestone.
Its goal: answer questions about third-party liability (OC), own-damage (AC) and assistance cover in
plain sentences, **only from** the insurer's public general terms of insurance (OWU) and with the
source under every answer, and otherwise hand the case to a human consultant with a structured
summary. Every claim about quality, cost and latency will be a number from a script in this repo.

> **Status:** the search is built and measured; it does not answer customers yet (M4 and M5).
> For 107 of 122 test questions the first 5 chunks have the answer, with hybrid search and a reranker.
> M0–M2 are done, M3 is under way: the search is chosen, the overlap of the chunks is measured once more.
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
  hash changed; 122 questions with the exact quote that answers them and 15 that nothing answers;
  `make compare` scores every model and chunker on them ([results](#embedding-models-and-chunking-m2)).
- **Tables a search can use.** Each row is one line with its column names, placed under the sentence that
  announces it. With `bge-m3` cut by heading, all six questions about tables have their answer in the
  first 5 chunks, five of them in the first one; before, no chunk held it. One insurer's table has its variant names moved by a column, which would have promised a 650 km tow to the wrong
  customers; it is left out, with the reason ([decision 0012](docs/decisions/0012-tables-in-chunks.md)).
- **Readiness that cannot hang.** Each dependency probe runs concurrently under its own deadline; a
  hanging or failing service gives 503 with its name and `timeout` or the exception type; the full reason goes to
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
  GOLD[137 test questions] --> CMP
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
| `konsultant_ai.retrieval` | Chunkers, embedding models, vectors on disk, Polish word forms for BM25, the index in Qdrant with hybrid search | built; reranking in M3 |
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
| Which embedding model and chunking work best on Polish policy terms? | M2 | cut by heading; `bge-m3` and `multilingual-e5-large` tie (96 and 92 of 122), table below |
| How much do BM25 (with and without lemmatisation), hybrid search and a reranker add? | M3 | a reranker: from 96 to 106 of 122; BM25 beside it: a tie, with or without lemmatisation (107 and 106), table below |
| Does the hand-off summary spare the consultant a question back to the customer? | M5 | not measured yet |
| How often does it answer one of 15 questions the terms do not cover? The right answer is a hand-off. | M6 | not measured yet |
| Do PII masking and injection classifiers hold on Polish data and attacks, also inside retrieved documents? | M7 | not measured yet |
| Bielik 11B in bf16, FP8 and NVFP4: memory, latency, quality | M9 | not measured yet |

### Embedding models and chunking (M2)

<!-- make compare: start -->

`make compare`, 2026-12-28:

| Model | Cut | Chunks | recall@5 | MRR@5 | nDCG@5 | Polish | English | OC statute | AC, assistance | in the first 50 |
|---|---|---|---|---|---|---|---|---|---|---|
| multilingual-e5-large | by size | 507 | 0.67 (82 of 122) | 0.47 | 0.52 | 71 of 107 | 11 of 15 | 5 of 15 | 77 of 107 | 113 of 122 |
| multilingual-e5-large | by paragraph | 515 | 0.72 (88 of 122) | 0.50 | 0.56 | 77 of 107 | 11 of 15 | 7 of 15 | 81 of 107 | 120 of 122 |
| multilingual-e5-large | by heading | 634 | 0.75 (92 of 122) | 0.54 | 0.59 | 81 of 107 | 11 of 15 | 6 of 15 | 86 of 107 | 118 of 122 |
| bge-m3 | by size | 507 | 0.64 (78 of 122) | 0.43 | 0.48 | 68 of 107 | 10 of 15 | 5 of 15 | 73 of 107 | 117 of 122 |
| bge-m3 | by paragraph | 515 | 0.69 (84 of 122) | 0.48 | 0.53 | 75 of 107 | 9 of 15 | 4 of 15 | 80 of 107 | 118 of 122 |
| bge-m3 | by heading | 634 | 0.79 (96 of 122) | 0.55 | 0.61 | 84 of 107 | 12 of 15 | 6 of 15 | 90 of 107 | 122 of 122 |
| Qwen3-Embedding-0.6B | by size | 507 | 0.60 (73 of 122) | 0.36 | 0.42 | 65 of 107 | 8 of 15 | 4 of 15 | 69 of 107 | 112 of 122 |
| Qwen3-Embedding-0.6B | by paragraph | 515 | 0.60 (73 of 122) | 0.38 | 0.44 | 65 of 107 | 8 of 15 | 4 of 15 | 69 of 107 | 115 of 122 |
| Qwen3-Embedding-0.6B | by heading | 634 | 0.65 (79 of 122) | 0.38 | 0.45 | 69 of 107 | 10 of 15 | 5 of 15 | 74 of 107 | 117 of 122 |

<!-- make compare: end -->

recall@5 counts the questions whose whole quote from the policy terms is in one of the first 5 chunks,
searched in the documents of the customer's insurer and in the OC statute; the 15 questions about the
statute name no insurer, so they search all six documents. A chunk has at most 450 tokens and repeats up to
90 of the previous one; cut by heading, it starts with the title of its chapter
([decision 0010](docs/decisions/0010-chunking.md)). A difference of one or two
questions is a tie, and no questions are held out: the table compares variants, it does not promise
the same accuracy on new questions. The two best models are a tie too: `bge-m3` alone finds
15 answers and `multilingual-e5-large` alone 11, a split that chance can give (sign test, p = 0.56).
For 7 questions the terms repeat the same sentence under another variant of the cover, and this table
counts that chunk as right for every row ([`eval/README.md`](eval/README.md)).

What it says about the next step (M3), for `bge-m3` cut by heading: it finds 90 of 107 answers in the
insurers' terms and only 6 of 15 in the statute, and all 122 are in the first 50 chunks, so a reranker of
50 candidates could reach every one.

### Hybrid search and reranking (M3)

<!-- make compare-search: start -->

`make compare-search`, 2026-12-28:

| Search | Reranker | recall@5 | MRR@5 | OC statute | AC, assistance | in the first 20 | p95, s |
|---|---|---|---|---|---|---|---|
| by meaning | none | 0.79 (96 of 122) | 0.55 | 6 of 15 | 90 of 107 | 111 of 122 | 0.39 |
| + BM25, words as written | none | 0.68 (83 of 122) | 0.48 | 5 of 15 | 78 of 107 | 109 of 122 | 0.07 |
| + BM25, dictionary forms | none | 0.71 (87 of 122) | 0.50 | 5 of 15 | 82 of 107 | 111 of 122 | 0.10 |
| + BM25, dictionary forms, DBSF | none | 0.66 (80 of 122) | 0.48 | 5 of 15 | 75 of 107 | 113 of 122 | 0.05 |
| by meaning | bge-reranker-v2-m3 | 0.87 (106 of 122) | 0.75 | 7 of 15 | 99 of 107 | 111 of 122 | 2.12 |
| + BM25, words as written | bge-reranker-v2-m3 | 0.87 (106 of 122) | 0.77 | 7 of 15 | 99 of 107 | 109 of 122 | 1.81 |
| + BM25, dictionary forms | bge-reranker-v2-m3 | 0.88 (107 of 122) | 0.77 | 7 of 15 | 100 of 107 | 111 of 122 | 1.85 |
| + BM25, dictionary forms, DBSF | bge-reranker-v2-m3 | 0.88 (107 of 122) | 0.76 | 9 of 15 | 98 of 107 | 113 of 122 | 1.81 |
| by meaning | Qwen3-Reranker-0.6B | 0.84 (103 of 122) | 0.65 | 6 of 15 | 97 of 107 | 111 of 122 | 5.44 |
| + BM25, words as written | Qwen3-Reranker-0.6B | 0.86 (105 of 122) | 0.66 | 7 of 15 | 98 of 107 | 109 of 122 | 5.21 |
| + BM25, dictionary forms | Qwen3-Reranker-0.6B | 0.86 (105 of 122) | 0.67 | 7 of 15 | 98 of 107 | 111 of 122 | 5.22 |
| + BM25, dictionary forms, DBSF | Qwen3-Reranker-0.6B | 0.87 (106 of 122) | 0.68 | 8 of 15 | 98 of 107 | 113 of 122 | 5.20 |

One thing changed at a time, answers in the first 5 (exact sign test):

- a reranker: 13 questions gained, 3 lost, p = 0.021
- BM25 beside the meaning: 2 questions gained, 1 lost, p = 1.000
- dictionary forms instead of words as written: 2 questions gained, 1 lost, p = 1.000
- DBSF instead of RRF: 2 questions gained, 2 lost, p = 1.000
- Qwen3 instead of bge as the reranker: 1 questions gained, 4 lost, p = 0.375

<!-- make compare-search: end -->

More is better in every column but the last. "In the first 20" counts the answers that a reranker gets to
read. The rule that picks the search was written before the run
([decision 0017](docs/decisions/0017-search-for-the-service.md)):

- **The service gets hybrid search with `bge-reranker-v2-m3`:** 107 of 122.
- **The gain comes from the reranker.** BM25 beside the meaning is a tie here. It stays for questions that
  name a paragraph, where it found 31 of 32 answers against 20 (2026-12-27, chunks without chapter titles).
- **Without a reranker BM25 makes the first 5 worse:** 87 answers, against 96 by meaning alone.
- **15 answers are still missed,** 8 of them in the statute. For 11 of the 15 the search does not bring the
  chunk into the first 20, so a better reranker would not help them.
- **The time is of a laptop** (M3 Pro, other programs running): about 2 seconds with the reranker. The first
  search of a question always runs first, so do not compare its time with the others. M9 measures a GPU.
- **Sparse vectors from bge-m3** were a tie with BM25 (108 and 107), so their code is gone
  ([decision 0016](docs/decisions/0016-token-weights-from-bge-m3.md)).
- **30 of the questions asked in a few words** ("zgubiony kluczyk co zrobić"): 24 answers in the first 5, as
  many as when the same 30 are asked in full (`make compare-search SHORT=1`).

## How it is kept correct

| Net | What it pins | Tests (2026-12-28) |
|---|---|---|
| Unit | readiness rules, hash-checked downloads, chunkers, tables, Polish word forms, the rules of the test questions, ranking metrics by hand and against scikit-learn, both comparisons on tiny documents, the sign test against SciPy, what the reranker reads and the order it gives, the paid drafting request | 231 |
| Guardrails | the agent hook, git hooks, audit clock, docs check, agent settings: refused and allowed cases | 285 |
| Integration | each real client (Qdrant, Redis, Postgres) answers and yields to the event loop; search by meaning, by words and by two lists joined in Qdrant, never outside the insurer's documents; the four searches that are compared | 16 |
| Corpus | on the real documents, locally: every quote on its page and whole in a chunk, no chunk over 450 tokens, chapters in order and every variant of Allianz assistance named in its chunks, every table under the sentence that announces it, the real Polish model | 27 |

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

Python 3.14 · FastAPI · Pydantic 2 · httpx · qdrant-client · redis-py · psycopg 3 · uv · ruff ·
basedpyright · import-linter · pytest · scikit-learn (to check the metrics) — Docling · sentence-transformers ·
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
make compare-search     # score 4 searches, each without a reranker and with two (slow; needs a GPU)
make test-corpus        # quotes, chunks, tables and word forms on the real documents; downloads the
                        # Polish spaCy model, 27 MB, GPL-3.0 (see License)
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
