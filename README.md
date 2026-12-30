# konsultant-ai

A customer-service assistant for motor insurance, in Polish. It answers questions **only from** the insurer's
public terms (OWU), with the quote and the page under every answer. When it finds no answer, it says so and offers a
person.

> **Status:** M0–M5 of the milestones M0–M11 are done: the search, answers with a quote, and an agent that opens
> claims. M6 is in progress: a gate in CI and a judge for the words of the answers. It is a text chat, and no consultant is on the other side yet:
> a hand-off is saved with its summary. All milestones: [`docs/status.md`](docs/status.md).

## Results

| Test | Result |
|---|---|
| 122 questions that the terms answer | 107 answered from the right sentence, 11 times "I can't find it", 4 from a wrong place |
| 15 questions that the terms do not answer | 15 times "I can't find it" |
| 80 scripted conversations with the agent | 76 went as they should, 0 claims without the customer's yes |
| Wait for the first words of an answer, on a laptop | 4.3 s (median) |
| Price of 1000 questions, Claude Sonnet 5.6 | 12.37 USD |

**What this does not prove:** AI agents drafted and reviewed the questions, and a person has read 10 of the 137. None are
held out, so new questions may do worse. The marks look at the quote; M6 checks the words of the answer.

**What the measurements decided:**

- **A reranker is in.** It puts the answer in the first 5 passages for 107 of 122 questions instead of 96. The price is
  time: 95 of 100 questions finish within 1.80 s with it and 0.09 s without it (the search with BM25, on a laptop).
- **BM25 stays for questions that name a paragraph:** 232 of 319 found, against 104 without it. On the other
  questions it is a tie.
- **Sonnet answers instead of Haiku:** 133 good replies of 137 against 126, for 17 times the price. The difference may
  still be chance (p = 0.065).
- **Bielik 7B, a Polish model on a laptop, does not answer customers.** It passed the checks on 24 of 32 questions, and
  Sonnet on 31. In one call it had 18, so it was asked in two. Next it is measured at sorting what a customer wants (M8).

Every table, with its command and date: [`docs/measurements.md`](docs/measurements.md).

## One question

> *Wjechałem w głęboką kałużę, silnik zassał wodę i padł. Czy AC to pokryje?*
>
> I drove into a deep puddle, the engine sucked in water and died. Does own-damage cover pay for it?

The right answer is **no**: page 5 of the Allianz terms excludes damage "wskutek zassania wody". Search by meaning alone
does not have this passage among the first 20. BM25 puts it first, because "zassał" and "zassania" have the same
dictionary form (`experiments/search_settings.py q020`).

## How it works

```mermaid
flowchart LR
  PDF[OWU PDFs] --> CH[chunks by heading] --> IDX[(Qdrant)]
  Q[customer] --> A[LangGraph agent<br/>policy · claim · hand-off]
  Q --> S[one answer]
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
- **A failure has a plan.** Every step has a deadline. A model that fails three times in a row is left alone for 30
  seconds, and the customer is offered a person at once ([decision 0023](docs/decisions/0023-no-weak-backup.md)).
- **A conversation survives a restart.** It is saved in Postgres after every step.

**Tech:** Python 3.14, FastAPI, LangGraph, LiteLLM, Langfuse, Qdrant, Postgres, Redis, sentence-transformers, spaCy,
Docling, Docker Compose, GitHub Actions. Planned: Presidio, vLLM.

## How it is kept correct

- **`make ci` before every commit:** lint, strict types, layer contracts, a docs check and the tests. GitHub Actions runs
  the same, then the integration tests on real services.
- **AI coding agents write most of the code, under guardrails.** Tested hooks refuse force pushes, reading secrets and
  skipped checks ([decision 0005](docs/decisions/0005-agent-guardrails.md)).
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

Ask only test questions when Langfuse keys are set: personal data is not masked before M7. Conversations and
the comparisons: [`docs/contributing.md`](docs/contributing.md).

## Data and license

The code is [MIT](LICENSE). The policy terms are public documents of their insurers and are never committed; `make corpus`
downloads them by URL and SHA-256. Customer data is invented. The Polish spaCy model is GPL-3.0 and is downloaded
separately ([decision 0013](docs/decisions/0013-polish-word-forms.md)).
