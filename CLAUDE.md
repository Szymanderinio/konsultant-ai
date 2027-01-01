# konsultant-ai: agent map

A Polish customer-service assistant for motor insurance (OC, AC, assistance). It answers from public
policy terms (OWU) only with a citation, and hands the case to a human otherwise. Every claim about
quality, cost or latency is a number from a measurement in this repo.

Where things are, one place each:
- What we build and how a milestone is accepted: [`docs/spec.md`](docs/spec.md) · progress:
  [`docs/status.md`](docs/status.md) · every measurement: [`docs/measurements.md`](docs/measurements.md).
- How the code is laid out and where new code goes: [`docs/architecture.md`](docs/architecture.md).
- Why it is built this way (dated, with the evidence): [`docs/decisions/`](docs/decisions/README.md).
- What counts as a good test: [`docs/testing.md`](docs/testing.md) · how to work here:
  [`CONTRIBUTING.md`](CONTRIBUTING.md).
- Mistakes already made, and the rule each became: [`docs/lessons.md`](docs/lessons.md).

## Rules for every agent (subagents too)

1. **Spec first.** Work starts from a milestone in `docs/spec.md` and its acceptance criteria. No
   criterion, no code: write the criterion first, as a command that passes or fails.
2. **No guessing, no conclusions without facts.** Every claim, recommendation and change rests on a
   test, a measurement or a source read in this session, and names it; so do a model id, an API field,
   a CLI command, a library default and a price. A proposal starts with how large production systems do
   it (named source) and what the change costs the user of the product. A tie proves nothing, nor do
   examples picked by the author. No facts yet: say so and measure first, with the deciding result
   committed before the run. A yes from the user does not replace the test.
3. **A result is a measurement.** README and docs quote numbers produced by a script in this repo, with
   the command and the date. An estimate is labelled as an estimate and never shown as a result.
4. **Tests ship with the change** and follow `docs/testing.md`: each test asserts a real outcome and
   fails on the bug it guards. A bug fix starts with a test that reproduces it.
5. **Async all the way.** Request paths are `async def` with async clients. A blocking call goes through
   `asyncio.to_thread`, a model through `TermsSearch`. Every external call has a deadline (`asyncio.timeout`, `open_pool`).
6. **Secrets stay in `.env`.** Never read, print or copy `.env`; the names are in `.env.example`.
   Code gets a key only as a `SecretStr` field of `Settings` (`src/konsultant_ai/config.py`).
   Errors that leave the process carry the exception type, not its message.
7. **Paid runs need a yes** to a written cost estimate: GPU time, and every run that calls Claude (20 USD
   on 2027-01-01, never more). Look for a free way first; stop a run when its rule has failed.
8. **Decisions are recorded.** A choice someone could reasonably make differently (a library, a model,
   a threshold, a layout) gets a record in `docs/decisions/` from `0000-template.md`, status
   `Proposed` until the user accepts it. Code may build on a `Proposed` record; a record that must be
   accepted first says so in its Status.
   A new dependency (dev ones too) or model is researched before it is proposed, and the user sees the result before
   a yes. Dependency: GitHub stars, monthly PyPI downloads, last release, license, wheels for our Python, what it pulls
   into CI, two alternatives; not widely used: not added. Model: the list in the template, under Context.
9. **Commits:** one finished step each, `make ci` green, explicit paths (`git add <path>`), English
   conventional subject, no AI attribution. One branch per milestone (`feat/m3-hybrid-reranking`), merged through a
   pull request: CI green, the owner's yes, squash, branch deleted. Git hooks check the message and
   secrets, the Bash hook refuses `git add -A`; never bypass either.
10. **Learn once.** A mistake goes to `docs/lessons.md`. The second time, it becomes a test, a hook or a
    rule here (the `wrapup` skill).
11. **A guard said no:** if the command was wrong, fix the command. If a guard refused legitimate
    work, stop, tell the user, and add the command to the guard's allowed tests; never rephrase a
    command to get past a guard. Throwaway scripts go to `scratch/` (ignored), not `experiments/`,
    which is type-checked and committed.

## Layout

```
src/konsultant_ai/
  api/        FastAPI transport: app factory, lifespan, routes, status codes
  health/     dependency probes and the readiness runner
  corpus/     source list, hash-checked downloads, Docling conversion (`make corpus`), text and tables
  retrieval/  chunkers, embedding models, vectors (M2); words for BM25, hybrid search, reranker (M3); `terms.py`, the search of the service (M4)
  answering/  numbered sentences, the prompt, the call through LiteLLM, the check of the streamed reply, the breaker (M4); the filters that read each message (M7, M8)
  agent/      a conversation in LangGraph: steps, four tools, the yes before a claim, tables in Postgres, changed by the steps in `migrations/` (M5)
  evaluation/ the golden set (M1); ranking metrics, `make compare` (M2); the agent on scripts (M5); from M6 the judge
  guardrails/ masking of personal data, filters for attacks (M7) · config.py: Settings from the environment and `.env`
tests/
  unit/         fast, no services
  integration/  against compose.yaml (`-m integration`)
  repo_tools/   the guardrails in tools/
  corpus/       quotes, chunks and tables of the converted documents (`make test-corpus`)
eval/         golden.jsonl (137 questions), scenarios.jsonl (20 conversations) and how they were made
data/         sources.toml (URLs and SHA-256, committed); raw/, converted/, cache/, models/ are git-ignored
tools/        hooks/ (Claude Code), git_hooks/, audit_due.py, docs_check.py, planted_bugs.py, readme_media.py
docs/         spec, status, measurements, architecture, decisions/, testing, lessons, audits/
```

Imports go down only; import-linter checks the layers (`docs/architecture.md`).

## Commands

- `make install` (uv sync + git hooks) · `make up` / `make down` (Qdrant, Redis, Postgres)
- `make ci`: lint (ruff, format, basedpyright, import-linter), docs check, audit clock, tests
- `make corpus` · `make lemma-model` · `make index` (what the service searches; Haiku reads the terms first, 0.07 USD) · `make compare` (models x chunkers) · `make compare-search` (searches x rerankers) · `make compare-answers` (answering models; costs about 2 USD, `BATCH=1` half) · `make gate` (after a change of the answering prompt or `ANSWERS_WITH`, not for the agent; about 0.25 USD) · `make compare-guards` (filters for attacks; about 0.15 USD) · `make compare-harm` (filters for a crisis and a threat; about 0.50 USD, `SECOND=1` 0.20) · `make compare-sorting` (what a customer wants; about 0.10 USD) · `make compare-masking` (what the masking lets through; free) · `make judge` (needs Ollama; free) · `make tables` (Postgres, for the agent) · `make compare-agent` (the 20 conversations; about 1.25 USD) · `make hand-offs` (what a consultant gets; about 1 USD)
- `make test` (no services) · `make test-integration` (starts the services) · `make dev` (API :8000)

## Skills

- `milestone`: start a milestone from the spec (criteria first, tests first).
- `audit`: the periodic quality audit; `make ci` fails when one is overdue.
- `wrapup`: end of a session: lessons, status, rules.

## Traps

- The Bash hook, the deny rules and this file load only in a session started in this folder.
- Host ports are not the defaults: Postgres 55433, Redis 56379, Qdrant 56333 (its image has no curl).
- `pytest` deselects `integration` and `corpus` by default; `filterwarnings = error` turns any warning into a failure.
- Search with `rg` or `git grep`: they skip ignored files. `grep -r` over the repo also reads `.env`,
  and the Bash hook refuses it.
- Language: everything in the repo in English; the user is answered in Polish.
