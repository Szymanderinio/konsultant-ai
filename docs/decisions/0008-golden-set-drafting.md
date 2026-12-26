# 0008 Golden set: drafted by Claude Sonnet 5.6, reviewed by agents that did not draft it

## Status

Accepted (2026-12-22, reviewed with the owner). The model and the cost estimate were approved
before the run.

## Context

M1 needs 90 golden items (60 answerable in Polish, 15 in English, 15 unanswerable), each answerable
one with document, page and a verbatim quote. Writing them by hand takes most of a day; drafting
them with an LLM is fast, but a model can invent a quote or misread a clause, so every item is
reviewed by something other than the model that wrote it (docs/spec.md, M1).

Measured and read on 2026-12-22:

- Prices (https://platform.claude.com/docs/en/about-claude/pricing): Sonnet 5.6 2 / 10 USD per
  million input / output tokens, Haiku 5.5 0.10 / 0.50, Opus 5.6 4 / 20.
- Input for the six documents, counted with the free `count_tokens` endpoint:
  368 657 tokens (`uv run python -m konsultant_ai.evaluation.draft`). With ~25 000 output tokens the
  estimate is 0.99 USD on Sonnet 5.6; an earlier estimate from a characters-per-token guess
  (213 000 tokens, 0.66 USD) was too low.
- Structured outputs (https://platform.claude.com/docs/en/build-with-claude/structured-outputs and
  `/later-models`): a JSON schema in `output_config`; parse only when `stop_reason` is `end_turn`;
  `schema_enforcement_failed` is billed and not retried by the SDK.

## Decision

Claude Sonnet 5.6 drafts the items, one call per document plus one for unanswerable questions, with a
JSON schema. Every draft's quote is checked against its page at once. Then two independent review
passes by agents that did not draft (substance: does the quote answer the question and does the
reference answer say only what the quote says; coverage: are unanswerable questions really
unanswerable, duplicates, English items), a revision of every flagged item, a verification of the
revision, and the owner decides only the items still in doubt. The run's tokens and cost (from the
responses' `usage`) and what each pass changed go to `eval/README.md`.

Each item carries `insurer`, the customer's insurer: retrieval searches only that insurer's documents
plus the shared OC statute. The first review found 37 questions whose correct answer differs between
insurers (e.g. reporting a theft: 48 h at Allianz, the next working day at PZU, 7 days at Generali);
a contact centre serves one company's knowledge base, so the owner chose a filter over naming the
insurer in every question (2026-12-22). Statute items and unanswerable items have no insurer.

## Alternatives

- Naming the insurer in each question: no filter needed, but the questions read less like customers.
- Only questions with the same answer in every document: easier, and loses the typical questions.

- Haiku 5.5: about 0.05 USD, but a cheaper model makes more wrong quotes, and every wrong quote costs
  review time, which is the scarce resource here.
- Opus 5.6: about twice the cost of Sonnet; not needed for extracting passages.
- Hand-written items only: most reliable, but a full day of work.

## Consequences

The set reflects what Sonnet found worth asking: the review checks each item, not whether the set
covers every clause. A second drafting run on new documents uses the same script and the same review.
