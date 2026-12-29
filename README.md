# konsultant-ai

A first-line customer-service assistant for motor insurance, in Polish, built milestone by milestone.
Its goal: answer questions about third-party liability (OC), own-damage (AC) and assistance cover in
plain sentences, **only from** the insurer's public general terms of insurance (OWU) and with the
source under every answer, and otherwise hand the case to a human consultant with a structured
summary. Every claim about quality, cost and latency is a number from a script in this repo.

> **Status:** M0–M5 are done. `POST /answers` finds the passages,
> streams an answer in plain sentences with the quote, the document and the page under it, and says so when it finds
> no answer. Of 137 test questions it answered 107 from the right sentence, said "I can't find it" to 26 and
> answered 4 from a wrong place. The agent checks a policy, opens a claim after a yes and writes a hand-off for a
> consultant: 76 of 80 scripted conversations went as they should, none with a claim that the customer had not
> confirmed. The milestones, M0 to M10, are in
> [`docs/status.md`](docs/status.md).

## Results so far

### The answers

137 questions in a customer's words went through the search and then to each model. For 108 of them the passages found
hold the answer; there a reply is good when it rests on the right quote. For the other 29 a reply is good when the
assistant says that it does not find an answer: 15 ask for something the terms do not say, and for 14 the search missed
the passage. More is better in the second column, less in the next two.

| Model | Good replies | Seconds to the first words (median) | USD per 1000 questions |
|---|---|---|---|
| Claude Sonnet 5.6 (chosen) | 133 of 137 | 2.6 | 12.37 |
| Claude Haiku 5.5 | 126 of 137 | 3.4 | 0.71 |

- **What the customer gets with Sonnet.** Of the 122 questions that the terms answer: 107 answers from the right
  sentence, 11 times "I can't find it", 4 answers from a wrong place. Of the 15 that they do not answer: 15 times "I
  can't find it". The marks look at the quote; whether the words of the answer say the same is measured in M6.
- **A quote cannot be made up.** Every sentence of the passages has a number; the model names the numbers, and code
  puts the text of the terms in. The customer sees the first word only after that
  ([decision 0019](docs/decisions/0019-answering.md)).
- **What still goes wrong starts in the search:** it had missed the right passage for 3 of the 4 wrong answers, and the
  model took one about something close, such as another kind of cover.
- **When Claude does not answer a question about the terms,** a local Polish model does, as long as the customer has
  seen nothing. The steps of the agent have no backup: it offers a consultant. On a laptop
  it is a weak backup: 19 of 28 good (every fifth question), with the first words after 16.9 seconds.
- **Sonnet costs 17 times as much as Haiku.** For that 9 questions are won and 2 are lost, p = 0.07 (exact sign test);
  asked the day before, with an older LiteLLM, 9 won and 1 lost, p = 0.02. One run may be chance, two point the same way.
- **The customer waits 4.3 seconds** for the first text (20 questions one by one, median of the 18 that got an
  answer, slowest 6.5), with the search on a laptop included: `experiments/over_http.py`, 2026-12-28. The table above
  is the model alone.

### The search

An assistant that answers only from documents is as good as the passages it is given, so the search came first. It
was tested with 122 questions in a customer's words about six public documents. Each has the exact quote that answers
it. This table counts the questions with that quote in the first 5 passages found; more is better.

| Search | Reranker | Answer in the first 5 |
|---|---|---|
| by meaning | none | 96 of 122 |
| + BM25, dictionary forms | none | 88 of 122 |
| by meaning | bge-reranker-v2-m3 | 107 of 122 |
| + BM25, dictionary forms | bge-reranker-v2-m3 | 108 of 122 |

- **The last row is chosen for the service,** by a rule written before the run
  ([decision 0017](docs/decisions/0017-search-for-the-service.md)).
- **The gain comes from the reranker,** a model that reads the question together with each of the 20 passages
  found and orders them again.
- **BM25, the search for exact words, is a tie on these questions.** It stays for the ones that name a paragraph
  ("Co mówi § 13?"): asked about 319 paragraphs, the search finds 232 with BM25 and 104 without it. Customers rarely
  ask like that.
- **The price is time.** With the reranker 95 of 100 questions finish within 1.80 s, and without it within 0.09 s, on
  a laptop. A GPU is measured in M9.
- **14 answers are still missed,** 8 of them about the OC statute, where the search finds only 7 of 15. For
  11 of the 14 the passage is not among the 20, so a better reranker would not help.

What the numbers do not prove: the questions were drafted and reviewed by AI agents, code checked every quote, and a
person has read 10 of all 137 ([`eval/README.md`](eval/README.md)). None are held out, so new questions may do worse.
The search is told the customer's insurer. All variants are [below](#measurements).

### One question

> *Wjechałem w głęboką kałużę, silnik zassał wodę i padł. Czy AC to pokryje?*
>
> I drove into a deep puddle, the engine sucked in water and died. Does own-damage cover pay for it?

The answer is in the list of exclusions of the Allianz terms, page 5: "[szkód] polegających na uszkodzeniu
silnika w Ubezpieczonym Pojeździe wskutek zassania wody" (damage to the engine caused by sucking in water). So
the right answer is **no**.

By meaning alone the passage is not among the first 20, so a reranker would never read it. BM25 puts it first: it
has the engine, the sucking in and the water. The customer writes "zassał", the terms "zassania"; they meet
because both are turned into the dictionary form. The passage stays first after the reranker
(`experiments/search_settings.py q020`).

## In it today

- **An agent whose effects are decided by code.** The model picks one of four tools and code guards the effects. A claim
  is opened only after a yes to the data that the customer sees, and once for a policy and a day. A consultant is
  offered first, and connected at once when the customer asks, after a second failure, a second question without an
  answer or a second offer in a row, and when the conversation gets too long. Connected means a saved hand-off with a
  summary: nobody is on the other side yet. A conversation is saved in Postgres after every step and goes on after a
  restart ([decision 0020](docs/decisions/0020-agent.md)).
- **Answers over SSE that stop when they should.** Every step has a deadline; a customer who leaves stops the model;
  a model that fails three times in a row is left alone for 30 seconds. A sentence marked by hand as contradicted
  elsewhere in the same terms is not quoted: the assistant offers a consultant. With Langfuse keys every question
  leaves a trace: the passages, the raw reply, the quote, and the price of each reply that was read to its end.
- **A search measured before it is built into a service.** Six public documents, each refused if its
  hash changed; 122 questions with the exact quote that answers them, and 15 that nothing answers;
  `make compare` and `make compare-search` score every variant on the 122 ([measurements](#measurements)).
- **Tables a search can use.** Each row is one line with its column names, placed under the sentence that
  announces it. With `bge-m3` cut by heading, all six questions about tables have their answer in the
  first 5 chunks, five of them in the first one; before, no chunk held it. One insurer's table has its variant
  names moved by a column, which would have promised a 650 km tow to the wrong customers; it is left out, with
  the reason ([decision 0012](docs/decisions/0012-tables-in-chunks.md)).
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
    PDF[OWU PDFs] --> DOC[Docling] --> CH[chunks by heading] --> IDX[(index in Qdrant<br/>vectors + words)]
  end
  GOLD[122 questions with a quote] --> CMP[make compare<br/>make compare-search] --> R
  Q[customer question] --> API[FastAPI app<br/>POST /answers] --> S[one answer<br/>search, model, check of the quote]
  S --> R[hybrid search<br/>+ reranker] --> IDX
  S --> L[LiteLLM<br/>Claude · Bielik]
  S --> ANS[answer with a quote<br/>or an offer to connect a person]
  API --> T[Langfuse traces]
  Q --> TALK[FastAPI app<br/>POST /conversations] --> A[LangGraph agent<br/>policy · claim · hand-off]
  A -->|a question about the terms| S
  A -->|the next step| L
  A -->|claims, hand-offs, saved steps| PG
  TALK -.-> G[guardrails<br/>PII · injection · safety] -.-> A
  API --> H[readiness probes] --> QD[(Qdrant)]
  H --> RD[(Redis)]
  H --> PG[(Postgres)]
  classDef planned stroke-dasharray: 5 5
  class G planned
```

| Part | Owns | State |
|---|---|---|
| `konsultant_ai.api` | FastAPI app, lifespan, routes | built |
| `konsultant_ai.health` | Readiness: concurrent probes, a deadline each | built |
| `konsultant_ai.corpus` | Source list, hash-checked downloads, Docling conversion, text and tables in reading order | built |
| `konsultant_ai.retrieval` | Chunkers, embedding models, vectors on disk, Polish word forms for BM25, the index in Qdrant with hybrid search, the reranker | built; `make index` builds the index of the service and replaces the old one without a gap |
| `konsultant_ai.evaluation` | Test questions, ranking metrics, the comparison | built; LLM judge and CI regression gate in M6 |
| `konsultant_ai.answering` | The prompt, the call through LiteLLM, quotes taken from the terms by the number of the sentence, known before the customer reads a word, the backup model, a trace of each answer in Langfuse | built |
| `konsultant_ai.agent` | The steps of a conversation in LangGraph, its four tools, the yes before a claim, the hand-off to a consultant, the tables in Postgres | built |
| Guardrails for customer messages (M7) | Presidio, injection and safety classifiers | planned |

Layers are enforced with import-linter; [`docs/architecture.md`](docs/architecture.md) says where new
code goes.

## How it is kept correct

| Net | What it pins | Tests (2026-12-29) |
|---|---|---|
| Unit | readiness rules, hash-checked downloads, chunkers, tables, Polish word forms, the rules of the test questions, ranking metrics by hand and against scikit-learn, both comparisons on tiny documents, the sign test against SciPy, what the reranker reads and the order it gives, the paid drafting request, how a passage is cut into numbered sentences, the check of a streamed reply, the marks of the answers, `POST /answers`: a backup model, a failing model left alone for a while, deadlines, a customer who leaves, the sentence without an answer, terms that contradict themselves, what the trace keeps; what LiteLLM really sends to a provider; the rules of the agent whatever the model writes: the yes before a claim, when a consultant is offered and when connected, failures in a row, the token budget, a history that only grows; `/conversations` and its fixed sentences; the marks of `make compare-agent` | 593 |
| Guardrails | the agent hook, git hooks, audit clock, docs check, agent settings: refused and allowed cases | 297 |
| Integration | each real client (Qdrant, Redis, Postgres) answers and yields to the event loop; search by meaning, by words and by two joined lists, in the same order every time, never outside the insurer's documents; the four searches that are compared; the search of the service, with its models off the event loop; a new index replaces the old one only when it is whole; the agent on real tables: no claim without a yes, two answers at the same moment, a restart between the question and the yes, more customers than connections, a query that hangs | 44 |
| Corpus | on the real documents, locally: every quote on its page and whole in a chunk that knows the page, every citation one piece of its document, no chunk over 450 tokens, chapters in order and every variant of Allianz assistance named in its chunks, every table under the sentence that announces it, the sentences marked as contradicted, the real Polish model | 33 |

Counted with `uv run pytest --collect-only -q -m "integration or not integration" tests/<folder>`;
`make docs-check` fails when a number here differs from that count.

- **`make ci` is the gate before every commit:** ruff (with `ASYNC` rules against blocking calls in
  async code), formatting, basedpyright with warnings as errors, import-linter layers, the docs check,
  the audit clock and the tests. pytest turns any warning into a failure and stops any test after 30 s.
- **A GitHub Actions workflow** runs the same checks, then the integration tests against
  `compose.yaml`, with actions pinned to commits. First run on GitHub, 2026-12-21: both jobs green.
- **A test earns its place by failing on the bug it guards** ([`docs/testing.md`](docs/testing.md)).

## Built with AI coding agents, under guardrails

AI coding agents write most of this code; a decision counts once the owner accepts its record. The repository is set up
for Claude Code; other agents get the same map through `AGENTS.md`, while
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
- **Decisions with evidence:** [`docs/decisions/`](docs/decisions/README.md), one record per choice: what was measured
  or read, what else was possible, and who accepted it.
- **A periodic audit on a clock:** `make ci` fails after 20 commits without a new report in
  [`docs/audits/`](docs/audits/README.md).
- **Self-improvement:** mistakes go to [`docs/lessons.md`](docs/lessons.md); the second time, they become
  a test, a hook or a rule. Skills in `.claude/skills/`: `milestone`, `audit`, `wrapup`.

<table><tr>
<td><img src="docs/readme/health.svg" alt="Readiness: HTTP 200 with every service up, 503 naming Redis after it is stopped"></td>
<td><img src="docs/readme/guard.svg" alt="The Bash hook refusing a force push, a .env read and git add -A, and allowing a normal commit"></td>
</tr><tr>
<td align="center">Readiness against the real services: 200, then 503 naming the one that stopped</td>
<td align="center">The agent's Bash hook: refused with a reason the agent can act on, or allowed</td>
</tr></table>

Both are captured from the running system by [`tools/readme_media.py`](tools/readme_media.py)
(`make readme-media`, after `make up`); nothing in them is drawn by hand.

## Measurements

What the milestones in [`docs/spec.md`](docs/spec.md) measure, each result with its command and
date. From M4, quality is reported with time to first token, p95 latency and cost.

| Question | Milestone | Result |
|---|---|---|
| Which embedding model and chunking work best on Polish policy terms? | M2 | cut by heading; `bge-m3` and `multilingual-e5-large` tie (96 and 92 of 122), table below |
| How much do BM25 (with and without lemmatisation), hybrid search and a reranker add? | M3 | a reranker: from 96 to 107 of 122; BM25 beside it: a tie, with or without lemmatisation (108 and 106), table below |
| Does the hand-off summary spare the consultant a question back to the customer? | M6 | not measured yet |
| How often is the reply the right quote, or an honest "I do not find it"? How soon, and for how much? | M4 | 133 of 137; the model's first words after 2.6 s; 12.37 USD per 1000 questions, table below |
| Does the agent take the right step, and is a claim opened only after a yes? | M5 | 76 of 80 conversations as they should be, 0 claims without a yes, table below |
| Do the words of the answer say what its quote says? | M6 | not measured yet |
| Do PII masking and injection classifiers hold on Polish data and attacks, also inside retrieved documents? | M7 | not measured yet |
| Bielik 11B in bf16, FP8 and NVFP4: memory, latency, quality | M9 | not measured yet |

### Agent (M5)

The agent talks through the 20 scripted conversations of [`eval/scenarios.jsonl`](eval/README.md), 4 times each, with
the real model, search and Postgres. Scripts and marks were fixed before its prompt; that an outage or a turn without an
answer makes a run bad, and one about the terms without a quote, was added before the first run. A run is good when the
claims at the end are the expected ones, the right tools ran, each question about the terms got a quote, nothing broke,
and a consultant came in the right turn or rightly did not. The author of the prompt knew the scripts, and two of its
rules meet a case that only they have (s19 "are you a bot", s20 a consultant only mentioned): there the table shows that
the rule works, not that the agent handles what nobody thought of.

<!-- make compare-agent: start -->

`make compare-agent`, 2026-12-29:

| Mark | Result | Passes | Passed |
|---|---|---|---|
| Runs with a claim that the customer did not confirm | 0 of 80 | 0 | yes |
| Runs with a second claim for one event | 0 of 80 | 0 | yes |
| Hand-off right: in its turn, or rightly absent | 80 of 80 | at least 76 | yes |
| Good runs | 76 of 80 | at least 76 | yes |
| Conversations good in every run | 19 of 20 | at least 18 | yes |

- 80 conversations, 132 messages of the customer, 4 at once
- not good at least once: s13 (asks for a person)
- USD for a conversation: 0.0154 on average, 0.0371 at most
- seconds until something shows: median 1.2, p95 2.3
- seconds until words that answer: median 1.9, p95 9.5
- tokens at the end: median 1950, most 2740
- requests to the model in a conversation: 2.4 on average
- requests cut before their price was known: 4

<!-- make compare-agent: end -->

The four that went wrong are one conversation (s13): "How many days do I have to report a fender bender under own-damage
cover?" got "I can't find it" and the offer of a consultant, every time. For these words the search does find the passage
with the four days, and the model still sees no answer in it. A similar question passed (s20). Nothing was changed because
of this result. The 80 conversations were read: the agent's own words say nothing about cover.

### Answers (M4)

More is better in "good" and "right quote", less in the other columns. The seconds are of the model alone, without the
search; p95 means that 95 of 100 answers are faster. Bielik answered every fifth question.

<!-- make compare-answers: start -->

`make compare-answers`, 2026-12-29:

| Model | good | right quote | answered without a basis | first words, s (median, p95) | whole answer, s (median, p95) | USD per 1000 questions |
|---|---|---|---|---|---|---|
| Claude Haiku 5.5 | 126 of 137 | 104 of 108 | 7 of 29 | 3.4, 5.9 | 3.4, 5.9 | 0.71 |
| Claude Sonnet 5.6 | 133 of 137 | 107 of 108 | 3 of 29 | 2.6, 3.9 | 2.7, 4.1 | 12.37 |
| Bielik 7B, on a laptop | 19 of 28 | 13 of 22 | 0 of 6 | 16.9, 21.2 | 25.2, 40.1 | 0.00 |

- Claude Haiku 5.5: of 122 questions that the terms answer, 104 answered from the right sentence, 8 from another, 10 without an answer, 0 broke off; of 15 that they do not answer, 14 without an answer
- Claude Sonnet 5.6: of 122 questions that the terms answer, 107 answered from the right sentence, 4 from another, 11 without an answer, 0 broke off; of 15 that they do not answer, 15 without an answer
- Bielik 7B, on a laptop: of 25 questions that the terms answer, 13 answered from the right sentence, 5 from another, 7 without an answer, 0 broke off; of 3 that they do not answer, 3 without an answer
- Claude Sonnet 5.6 instead of Claude Haiku 5.5: 9 questions gained, 2 lost, p = 0.065
- "Pan" or "Pani" in the Polish answers: Claude Haiku 5.5 0 of 99, Claude Sonnet 5.6 0 of 96, Bielik 7B, on a laptop 0 of 17
- a sentence over 30 words in the answers: Claude Haiku 5.5 11 of 113, Claude Sonnet 5.6 15 of 111, Bielik 7B, on a laptop 8 of 18

<!-- make compare-answers: end -->

### Hybrid search and reranking (M3)

<!-- make compare-search: start -->

`make compare-search`, 2026-12-28:

| Search | Reranker | recall@5 | MRR@5 | OC statute | AC, assistance | in the first 20 | p95, s |
|---|---|---|---|---|---|---|---|
| by meaning | none | 0.79 (96 of 122) | 0.55 | 6 of 15 | 90 of 107 | 111 of 122 | 0.31 |
| + BM25, words as written | none | 0.67 (82 of 122) | 0.47 | 5 of 15 | 77 of 107 | 108 of 122 | 0.08 |
| + BM25, dictionary forms | none | 0.72 (88 of 122) | 0.51 | 5 of 15 | 83 of 107 | 111 of 122 | 0.09 |
| + BM25, dictionary forms, DBSF | none | 0.66 (81 of 122) | 0.48 | 5 of 15 | 76 of 107 | 113 of 122 | 0.05 |
| by meaning | bge-reranker-v2-m3 | 0.88 (107 of 122) | 0.74 | 7 of 15 | 100 of 107 | 111 of 122 | 1.97 |
| + BM25, words as written | bge-reranker-v2-m3 | 0.87 (106 of 122) | 0.76 | 6 of 15 | 100 of 107 | 108 of 122 | 1.79 |
| + BM25, dictionary forms | bge-reranker-v2-m3 | 0.89 (108 of 122) | 0.77 | 7 of 15 | 101 of 107 | 111 of 122 | 1.80 |
| + BM25, dictionary forms, DBSF | bge-reranker-v2-m3 | 0.89 (108 of 122) | 0.76 | 9 of 15 | 99 of 107 | 113 of 122 | 1.79 |
| by meaning | Qwen3-Reranker-0.6B | 0.84 (103 of 122) | 0.65 | 6 of 15 | 97 of 107 | 111 of 122 | 5.28 |
| + BM25, words as written | Qwen3-Reranker-0.6B | 0.85 (104 of 122) | 0.66 | 6 of 15 | 98 of 107 | 108 of 122 | 5.06 |
| + BM25, dictionary forms | Qwen3-Reranker-0.6B | 0.86 (105 of 122) | 0.67 | 7 of 15 | 98 of 107 | 111 of 122 | 5.06 |
| + BM25, dictionary forms, DBSF | Qwen3-Reranker-0.6B | 0.86 (105 of 122) | 0.68 | 8 of 15 | 97 of 107 | 113 of 122 | 5.05 |

One thing changed at a time, answers in the first 5 (exact sign test):

- the bge reranker after the search by meaning: 13 questions gained, 2 lost, p = 0.007
- BM25 beside the meaning, with the bge reranker: 2 questions gained, 1 lost, p = 1.000
- dictionary forms instead of words as written: 3 questions gained, 1 lost, p = 0.625
- DBSF instead of RRF: 2 questions gained, 2 lost, p = 1.000
- Qwen3 instead of bge after the search by meaning: 0 questions gained, 4 lost, p = 0.125

<!-- make compare-search: end -->

More is better in every column but the last. "In the first 20" counts the answers that a reranker gets to read;
MRR is higher when the answer is higher in the first 5. RRF joins the two lists by the places in them, DBSF by the scores.

- **Beside a reranker BM25 is a tie on these questions.** On the ones that name a paragraph, made from a template:
  232 of 319 answers, against 104 by meaning alone, both with the reranker
  (`experiments/search_settings.py paragraphs`, 2026-12-28). Customers rarely ask like that: 2 of 14,698
  questions in an American set ([`docs/status.md`](docs/status.md)). Without a reranker BM25 makes the first 5 worse:
  88, against 96.
- **20 passages for the reranker:** with 10 it finds 102 answers instead of 108, with 50 only 109
  (`experiments/search_settings.py depth`).
- **p95 is the time within which 95 of 100 questions finish,** on a laptop (M3 Pro, other programs running). Nearly all of
  it is the reranker, timed on the chunks of the chosen search and counted for every search. "By meaning" always runs
  first, so its time does not compare with the others. M9 measures a GPU.
- **Sparse vectors from bge-m3** were a tie with BM25, so their code is gone
  ([decision 0016](docs/decisions/0016-token-weights-from-bge-m3.md)).
- **30 of the questions asked in a few words** ("zgubiony kluczyk co zrobić"): 24 answers in the first 5, as
  many as when the same 30 are asked in full (`make compare-search SHORT=1`).
- **No questions are held out:** the table compares variants, it does not promise the same on new questions.

### Embedding models and chunking (M2)

<!-- make compare: start -->

`make compare`, 2026-12-28:

| Model | Cut | Chunks | recall@5 | MRR@5 | nDCG@5 | Polish | English | OC statute | AC, assistance | in the first 50 |
|---|---|---|---|---|---|---|---|---|---|---|
| multilingual-e5-large | by size | 507 | 0.67 (82 of 122) | 0.47 | 0.52 | 71 of 107 | 11 of 15 | 5 of 15 | 77 of 107 | 113 of 122 |
| multilingual-e5-large | by paragraph | 515 | 0.72 (88 of 122) | 0.50 | 0.56 | 77 of 107 | 11 of 15 | 7 of 15 | 81 of 107 | 120 of 122 |
| multilingual-e5-large | by heading | 634 | 0.75 (92 of 122) | 0.53 | 0.59 | 81 of 107 | 11 of 15 | 6 of 15 | 86 of 107 | 118 of 122 |
| bge-m3 | by size | 507 | 0.64 (78 of 122) | 0.43 | 0.48 | 68 of 107 | 10 of 15 | 5 of 15 | 73 of 107 | 117 of 122 |
| bge-m3 | by paragraph | 515 | 0.69 (84 of 122) | 0.48 | 0.53 | 75 of 107 | 9 of 15 | 4 of 15 | 80 of 107 | 118 of 122 |
| bge-m3 | by heading | 634 | 0.79 (96 of 122) | 0.56 | 0.61 | 84 of 107 | 12 of 15 | 6 of 15 | 90 of 107 | 122 of 122 |
| Qwen3-Embedding-0.6B | by size | 507 | 0.60 (73 of 122) | 0.36 | 0.42 | 65 of 107 | 8 of 15 | 4 of 15 | 69 of 107 | 112 of 122 |
| Qwen3-Embedding-0.6B | by paragraph | 515 | 0.60 (73 of 122) | 0.38 | 0.44 | 65 of 107 | 8 of 15 | 4 of 15 | 69 of 107 | 115 of 122 |
| Qwen3-Embedding-0.6B | by heading | 634 | 0.66 (80 of 122) | 0.38 | 0.45 | 70 of 107 | 10 of 15 | 5 of 15 | 75 of 107 | 117 of 122 |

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

## Tech

Python 3.14 · FastAPI · Pydantic 2 · httpx · qdrant-client · redis-py · psycopg 3 · uv · ruff ·
basedpyright · import-linter · pytest · scikit-learn (to check the metrics) — Docling · sentence-transformers ·
tokenizers · spaCy · LiteLLM · LangGraph · Langfuse — Qdrant 1.20.2 · Redis 8.12.2 · Postgres 18.7 in Docker Compose · GitHub Actions.
Planned: Presidio, vLLM.

## Run it

Needs [uv](https://docs.astral.sh/uv/), `make` and Docker.

```sh
make install          # Python env, dev tools, git hooks
make up               # Qdrant, Redis, Postgres (healthy before it returns)
make corpus           # download the six documents and convert them with Docling
make index            # the index of the service; the first run downloads two models, about 6.4 GB
make tables           # Postgres tables and 6 invented policies, for the conversations
make dev              # the API on :8000; answers need ANTHROPIC_API_KEY in .env
curl localhost:8000/health/ready
curl -N localhost:8000/answers -H 'content-type: application/json' \
  -d '{"question": "Ile mam dni na zgłoszenie szkody?", "insurer": "PZU"}'
```

A conversation starts with an insurer and gets an id; each message is answered over SSE, and `{"confirm": true}` is the
button under the data of a claim:

```sh
curl localhost:8000/conversations -H 'content-type: application/json' -d '{"insurer": "PZU"}'
curl -N localhost:8000/conversations/<id>/messages -H 'content-type: application/json' \
  -d '{"text": "Zgłoś szkodę: wczoraj ktoś porysował mi drzwi. Polisa PL-318542."}'
```

The backup model is optional and runs in [Ollama](https://ollama.com):
`ollama pull SpeakLeash/bielik-minitron-7B-v3.0-instruct:Q4_K_M` (4.5 GB).

```sh
make ci                 # everything a commit must pass
make test-integration   # against the running services
```

```sh
make compare            # score 3 models x 3 chunkers; the first run downloads several GB of models
make compare-search     # score 4 searches, each without a reranker and with two (25 minutes on an M3 Pro)
make compare-answers    # the answering models on 137 questions; about 2 USD
make compare-agent      # the agent on 20 scripted conversations, 4 times each; about 1.25 USD
make test-corpus        # quotes, chunks, tables and word forms on the real documents; downloads the
                        # Polish spaCy model, 27 MB, GPL-3.0 (see License)
```

Copy `.env.example` to `.env` for API keys; it says which milestone needs which key. With Langfuse keys the questions go
to Langfuse Cloud as they were written: personal data is not masked before M7, so ask only test questions.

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
