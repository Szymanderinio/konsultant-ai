# Architecture

## Flow

Everything here is built. The README has a shorter diagram.

```mermaid
flowchart LR
  subgraph ingest [Ingest, offline]
    PDF[OWU PDFs] --> DOC[Docling] --> CH[chunks by heading] --> IDX[(index in Qdrant<br/>vectors + words)]
  end
  GOLD[122 questions with a quote] --> CMP[make compare<br/>make compare-search] --> R
  Q[customer question] --> API[FastAPI app<br/>POST /answers] --> M[masking<br/>PESEL, NIP, phone, plate]
  M --> S[one answer<br/>search, model, check of the quote]
  S --> R[hybrid search<br/>+ reranker] --> IDX
  S --> L[LiteLLM<br/>Claude]
  S --> ANS[answer with a quote<br/>or an offer to connect a person]
  S --> T[Langfuse traces]
  Q --> TALK[FastAPI app<br/>POST /conversations] --> M
  M --> A[LangGraph agent<br/>policy · claim · hand-off]
  A -->|a question about the terms| S
  A -->|the next step| L
  A -->|claims, hand-offs, saved steps| PG
  M -->|nobody waits for it| G[filter for attacks<br/>Claude Haiku] -->|an alarm| T
  M -->|the answer waits for it| HARM[filter for harm<br/>Claude Haiku] -->|a crisis, a threat<br/>or no verdict| PERSON[fixed text, and a<br/>consultant or the offer of one]
  M -->|it failed: nobody<br/>reads the message| PERSON
  API --> H[readiness probes] --> QD[(Qdrant)]
  H --> RD[(Redis)]
  H --> PG[(Postgres)]
```

This page says what each module owns and where new code goes.

## Modules today

| Module | Owns | Does not own |
|---|---|---|
| `konsultant_ai.api` | The app factory, lifespan (clients open and close), routes, status codes | What "healthy" means |
| `konsultant_ai.health` | The probes and the readiness runner: concurrency, deadlines, the report | HTTP |
| `konsultant_ai.agent` | One conversation (M5): the order of the steps (`graph.py`), what each step does (`steps.py`), what is saved (`state.py`), the four tools as the model sees them (`tools.py`), its rules and the fixed results of its tools (`prompt.py`), the steps that make its tables (`migrations/`), its reads and writes and the lock of a conversation (`store.py`), one message from the lock to the last event (`agent.py`) | The words about cover: `answering`. The fixed sentences: `api` |
| `konsultant_ai.answering` | One answer from the search to the last word: the prompt, the call through LiteLLM, the sentences with numbers, the check of the reply in the stream, the order of the models and the breaker in front of each, deadlines, the trace in Langfuse (M4); the filter for attacks that runs next to it, its alarm and the check of the terms before `make index` (`guard.py`, M7); the filter for harmful messages, for which the answer waits (`harm.py`, M8) | HTTP, the fixed sentences of the endpoint: that is `api` |
| `konsultant_ai.retrieval` | The three chunkers, the embedding models, vectors on disk, search by similarity (M2); the words of a text for BM25, the index in Qdrant, hybrid search and the reranker (M3); `TermsSearch`, the search the service calls, and `make index` (M4) | Whether the results are good: that is `evaluation` |
| `konsultant_ai.corpus` | The source list, hash-checked downloads, Docling conversion in a subprocess, text per page; headings, paragraphs and table rows in reading order | Chunking and search |
| `konsultant_ai.guardrails` | What a text is checked for before the assistant works with it: attacks, and personal data that is masked | What happens after an alarm: `answering`. Where the masking starts and what a failure of it does: `agent` and `api` |
| `konsultant_ai.evaluation` | The golden set (M1), ranking metrics and the comparison tables (M2, M3, M4), the agent on scripted conversations (M5), the labels, the judge, the gate and the batch (M6), the filters and the masking on messages (M7), harmful messages and sorting (M8) | How the search works |
| `konsultant_ai.config` | What differs between deployments, with its default: addresses, and keys as `SecretStr`; reads `.env` when present | Where the deployment puts its secrets. Deadlines and limits: constants next to the code that uses them |

## Layer rules

- Imports go down only: `api` → `health` | `evaluation` → `agent` → `answering` → `retrieval` → `corpus` | `guardrails` → `config`; siblings
  on one layer do not import each other. The evaluation runs the search and the answering it scores, and the golden
  set points at corpus documents, so `evaluation` sits above both. import-linter checks it in
  `make lint`.
- A new package gets its place in the `layers` contract in `pyproject.toml` in the same commit.
- Network clients are created once, in the lifespan, and passed in; nothing opens a client per call
  except where a decision record says why (the Postgres probe:
  [0003](decisions/0003-health-checks.md)) and in LiteLLM, which keeps its own client from its first call on.
- Request paths are `async def` with async clients; ruff's `ASYNC` rules flag the blocking calls they know
  (files, `time.sleep`, sync HTTP). They do not know the models: bge-m3, spaCy and the reranker block the event
  loop, so a request path calls them through `TermsSearch`, which has one thread for them (decision 0018).
  Nor do they know what a library does inside: after a reply LiteLLM asks Ollama about a model that is not on its
  price list, with a blocking request. `answering/gateway.py` puts our models on the list. The comparison scripts may block.
- What an endpoint streams is opened and closed by a `yield` dependency (`open_events` in `api/answers.py`, `open_turn`
  in `api/conversations.py`). When a customer leaves while words wait to be sent, FastAPI does not close the generator
  of the endpoint; for a conversation that would also keep its lock.
- LangGraph runs a step again from its first line after `interrupt`, so `confirm` does nothing but ask, and the claim
  is opened by the step after it. Any step may run twice after a crash, so what it writes must be safe to repeat: a
  claim and a hand-off have a unique key in Postgres.
- The history of a conversation only grows. Claude refuses a request in which an earlier message has changed.

## Where new code goes

- A route: `api/<area>.py` as a router factory that takes its dependencies; registered in `api/app.py`.
- A dependency check: a class with `name` and `async def check()` in `health/probes.py`, wired in the
  lifespan, with a unit test through the runner and an integration test against the real service.
- A document: an entry in `data/sources.toml` with the fields of the others, then `make corpus`; the
  files land in `data/raw/` and `data/converted/`, both git-ignored. Read its tables next to the PDF: one
  that would mislead goes to `skipped_table_pages` with the reason (decision 0012). A sentence that the same
  document contradicts elsewhere goes to `disputed`: the assistant offers a person instead of quoting it.
- A test question: replace one in `eval/golden.jsonl`. The counts (107, 15, 15) are fixed by the spec
  and by `REQUIRED_COUNTS` in `evaluation/golden.py`, so adding one changes those first. `make test`
  checks its shape and `make test-corpus` its quote.
- A chunker: a function in `retrieval/chunking.py`, added to `CHUNKERS`. An embedding model: an
  `EmbeddingModel` with a pinned revision in `retrieval/models.py`, added to `MODELS`; it must read at
  least 512 tokens, or chunks are cut without a warning.
  `make compare` picks up both. It runs on this machine and costs no money: a new model is a download
  and a few minutes of its GPU, a repeated run reads the saved vectors.
- A reranker: a `Reranker` with a pinned revision in `retrieval/rerank.py`, added to `RERANKERS`;
  `make compare-search` picks it up.
- A field that a search result carries: `Chunk`, and its payload in `build` and `chunk_of`. A script that
  scores something: `evaluation/`.
- A tool of the agent: its arguments and what the model reads about it in `agent/tools.py`, its step in
  `agent/steps.py`, its place in `onward` (`agent/graph.py`), its name in `Tool` (`evaluation/scenarios.py`), and
  a script that needs it in `eval/scenarios.jsonl` (a test counts 20, so one is replaced). A tool that changes something waits for a yes, like `open_claim`.
- A table or a column: `uv run alembic revision -m "..."` writes an empty step in `agent/migrations/versions/`; fill it, then `make tables`. A step that is in
  `main` does not change any more, because databases have had it ([0030](decisions/0030-changing-tables.md)). A new column of `hand_offs` needs the view
  `for_consultant` made again, as in `tests/integration/test_migrations.py`.
- A kind of personal data: its rule in `RULES` of `guardrails/personal.py`, its name in `Kind`, and in `KEPT` when the consultant
  needs the original. A rule is corrected on the messages that were read; new ones, by a writer who does not know it, decide.
- An experiment that is not product code: `experiments/`, outside the package.
- A new dependency goes in the main group when the service always needs it, in `dev` otherwise (also
  `anthropic`, which only the scripts of `evaluation` import). The models have their own groups: `embeddings`
  (sentence-transformers, torch) and `lemmas` (spaCy, which Presidio installs too). `make dev` starts with both. CI has neither: a test that
  starts the app gives it `no_answerer` from `tests/fakes.py`.
- An answering model: an `AnswerModel` in `answering/gateway.py`, its place in the order of `open_answerer`
  (`api/answers.py`), and a row in `CLAUDE` of `evaluation/compare_answers.py`. `ANSWERS_WITH` names the one that
  answers; `make gate` asks it, and its limit was measured for Sonnet.
- A sentence that the customer reads and no model writes: `api/answers.py` or `api/conversations.py`, in Polish and in
  English.
