# 0015 The reranker reads the variant in front of the text

## Status

Proposed (2026-12-28). The rule below was written before the questions it needs were searched.

## Context

A chunk names its variant (UNIQA) or its insurance (PZU) in the field `variant`, beside the text (decision
0010). The search does not read it. bge-reranker-v2-m3 orders the first 20 chunks by the question and the
text of each, so two chunks that differ by "4 days" and "15 days" look alike to it.

On the 41 questions that search in UNIQA or PZU, the variant in front of the text is a tie: 30 and 29 right
chunks in the first 5. Three questions written by hand by the author of the change moved to the first
place. That is no evidence: the author knew the chunks. Only 6 of the 26 questions about UNIQA and PZU
name a variant, so the set cannot answer this.

## Decision

Measure first, on new questions that name the variant or the insurance:

- About 49 questions: 25 about the four variants of UNIQA, 24 about the eight insurances of PZU. Agents
  write them from the documents alone, without knowing what is measured; another agent checks them.
  All that pass the check are used, and the list is closed before the first search.
  Closed on 2026-12-28: 47 of 49 passed
  ([`variant-questions.jsonl`](../../eval/drafts/variant-questions.jsonl)).
- The same 20 candidates from hybrid search, ordered twice by the reranker: by the text, and by the
  variant and the text. A chunk is right when it holds the quote and has the variant of the question.
- The reranker reads the variant if more right chunks are in the first 5 and an exact sign test on the
  questions that differ gives p < 0.05. Otherwise it reads the text alone.

## Alternatives

- The variant in the searched text: measured, loses two questions with both models (decision 0010).
- A filter by variant: needs the variant from the customer in every question; not measured.

## Consequences

Open until the measurement.
