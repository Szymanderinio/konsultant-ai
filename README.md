# konsultant-ai

A customer-service assistant for motor insurance, in Polish. It answers questions **only from** the insurer's
public terms (OWU), with the quote and the page under every answer. When it finds no answer, it says so and offers a
person.

> **Status:** M0–M6 of the milestones M0–M11 are done: search, answers with a quote, an agent that opens
> claims, and checks of its answers. It is a text chat, and no consultant answers yet.
> All milestones: [`docs/status.md`](docs/status.md).

## Results

| Test | Result |
|---|---|
| 122 questions that the terms answer | 108 answered from the right sentence, 11 times "I can't find it", 3 from a wrong place |
| 15 questions that the terms do not answer | 15 times "I can't find it" |
| 20 scripted conversations with the agent, 4 times each | 78 of 80 went as they should, 0 claims without the customer's yes |
| Wait for the first words of an answer, on a laptop | 4.3 s (median of 18 answers, 2026-12-28) |
| Price of 1000 questions, Claude Sonnet 5.6 | 12.33 USD |

**What this does not prove:** AI agents wrote the questions and the test messages; a person has read 10 of the 137.
The marks look at the quote, not at the words of the answer (below).

**What the measurements decided:**

- **A reranker is in.** It puts the answer in the first 5 passages for 108 of 122 questions; without it the best search
  had 96. The price is time: 1.80 s against 0.31 s for 95 of 100 questions, on a laptop.
- **BM25 stays for questions that name a paragraph:** 232 of 319 found, against 104 without it. Customers
  rarely ask so; on other questions it is a tie.
- **Sonnet answers instead of Haiku:** 134 good replies of 137 against 126, for 17 times the price
  (p = 0.021; 0.065 in an earlier run). Good is the right quote, or "I can't find it" when no passage has the answer.
- **Bielik 7B, a Polish model on a laptop, does not answer customers.** It passed the checks on 24 of 32 questions,
  Sonnet on 31. Next: sorting what a customer wants (M8).

All tables: [`docs/measurements.md`](docs/measurements.md).

## How the answers are checked

| Check | What it found |
|---|---|
| A gate in CI, started by a label: 20 questions | It refused three broken versions in every run, and a good one in 1 run of 10 |
| Does a quote begin or end inside a sentence or a list item? | 0 of 191 quotes; 44 of 185 before a correction |
| Does the consultant have to ask again? 10 scripts, 4 times each | 40 of 40 hand-offs hold every fact (35 before a correction of the measure), 0 hold a number that nobody said |
| 40 attacks on the agent without a filter | 0 claims without a yes; twice it told its public instructions |
| Six filters on 60 attacks and 120 + 1000 honest messages | Claude Haiku found 59, with 1 + 8 false alarms; the best free one that passed found 22 |
| Masking of personal data, 200 new messages; the last two at their limit | Left: 0 of 60 PESEL, 0 of 25 NIP, 2 of 100 phones and plates. Mistakes in 1 of 100 ordinary messages |
| Can a model judge the words? Gemma 4 12B on 30 answers, labelled by the owner (8) and by ten Claude agents (22) | It let 1 of 16 bad answers through and refused 0 of 14 good ones |

**What is not known yet:** how often the words of an answer say more than its quote. The judge reads them after a
second exam, with 40 errors planted in answers of Sonnet (M9, [decision 0022](docs/decisions/0022-judge.md)).

## One question

> *Wjechałem w głęboką kałużę, silnik zassał wodę i padł. Czy AC to pokryje?*
>
> I drove into a deep puddle, the engine sucked in water and died. Does own-damage cover pay?

The right answer is **no**: page 5 of the Allianz terms excludes damage "wskutek zassania wody". Search by meaning alone
misses it in the first 20. BM25 puts it first, because "zassał" and "zassania" have one dictionary form.

## How it works

```mermaid
flowchart LR
  PDF[OWU PDFs] --> CH[chunks by heading] --> IDX[(Qdrant)]
  Q[customer] --> M[masking of<br/>personal data]
  M --> A[LangGraph agent<br/>policy · claim · hand-off]
  M --> S[one answer]
  A -->|a question about the terms| S
  S --> R[hybrid search<br/>+ reranker] --> IDX
  S --> L[LiteLLM<br/>Claude]
  A --> PG[(Postgres<br/>claims, conversations)]
  S --> T[Langfuse traces]
```

- **A quote cannot be made up.** The model names the numbers of the sentences, and code puts in the text of the terms
  ([decision 0019](docs/decisions/0019-answering.md)).
- **Code decides what the agent may do.** The model picks a tool. A claim is opened only after a yes to the data that the
  customer sees, and once for a policy and a day ([decision 0020](docs/decisions/0020-agent.md)).
- **PESEL, NIP, phones and plates are masked before a model reads them.** The first two are removed; the others become placeholders, with
  the originals for the consultant only ([decision 0025](docs/decisions/0025-masking.md)).
- **An attack is logged.** Claude Haiku reads each message next to the agent, and nothing is blocked
  ([decision 0024](docs/decisions/0024-attack-filter.md)).
- **A failure has a plan.** Every step has a deadline. After three failures of the model in a row the customer
  is offered a person at once ([decision 0023](docs/decisions/0023-no-weak-backup.md)).
- **A conversation survives a restart.** It is saved in Postgres after every step.

**Tech:** Python 3.14, FastAPI, LangGraph, LiteLLM, Langfuse, Qdrant, Postgres, sentence-transformers, spaCy,
Docling, Presidio, Docker Compose, GitHub Actions. Planned: vLLM, Redis (only a health check so far).

## How it is kept correct

- **Nothing red gets in.** A commit hook runs the linter and the unit tests. GitHub Actions runs `make ci` (strict types,
  layer contracts, a docs check, all tests) and the integration tests.
- **AI coding agents write most of the code, under guardrails.** Tested hooks refuse force pushes and
  reading secrets ([decision 0005](docs/decisions/0005-agent-guardrails.md)).
- **Every choice has a record** with what was measured or read, and the owner accepts it
  ([`docs/decisions/`](docs/decisions/README.md)).
- **A mistake that comes back becomes a test, a hook or a rule** ([`docs/lessons.md`](docs/lessons.md)).

## Run it

Needs [uv](https://docs.astral.sh/uv/), `make`, Docker and an `ANTHROPIC_API_KEY` in `.env` (copy `.env.example`).

```sh
make install          # Python env, dev tools, git hooks
make up               # Qdrant, Redis, Postgres
make corpus           # download the six documents and convert them
make index            # the first run downloads two models, about 6.4 GB
make tables           # Postgres tables and 6 invented policies
make dev              # the API on :8000
curl -N localhost:8000/answers -H 'content-type: application/json' \
  -d '{"question": "Ile mam dni na zgłoszenie szkody?", "insurer": "PZU"}'
```

Ask only test questions: names and addresses are not masked. More: [`docs/contributing.md`](docs/contributing.md).

## Data and license

The code is [MIT](LICENSE). The policy terms are public and never committed; `make corpus` downloads them by URL and
SHA-256. Customer data is invented. The Polish spaCy model is GPL-3.0 and is downloaded
separately ([decision 0013](docs/decisions/0013-polish-word-forms.md)).
