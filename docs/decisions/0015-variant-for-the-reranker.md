# 0015 The reranker reads the variant in front of the text

## Status

Accepted (2026-12-28, by the rule below). The rule (`d771d50`) and the closed list of questions
(`cbb82be`) were committed before the measurement. The owner agreed to the change and asked for the test.

## Context

A chunk names its variant (UNIQA) or its insurance (PZU) in the field `variant`, beside the text (decision
0010). The search does not read it. bge-reranker-v2-m3 orders the first 20 chunks by the question and the
text of each, so two chunks that differ by "4 days" and "15 days" look alike to it.

On the 41 questions that search in UNIQA or PZU, the variant in front of the text is a tie: 30 and 29 right
chunks in the first 5. Three questions written by hand by the author of the change moved to the first
place. That is no evidence: the author knew the chunks. Only 6 of the 26 questions about UNIQA and PZU
name a variant, so the set cannot answer this.

## Decision

The reranker reads the variant and the text of a chunk. The rule that decided, on new questions that name
the variant or the insurance:

- About 49 questions: 25 about the four variants of UNIQA, 24 about the eight insurances of PZU. Agents
  write them from the documents alone, without knowing what is measured; another agent checks them.
  All that pass the check are used, and the list is closed before the first search.
  Closed on 2026-12-28: 47 of 49 passed
  ([`variant-questions.jsonl`](../../eval/drafts/variant-questions.jsonl)).
- The same 20 candidates from hybrid search, ordered twice by the reranker: by the text, and by the
  variant and the text. A chunk is right when it holds the quote and has the variant of the question.
- The reranker reads the variant if more right chunks are in the first 5 and an exact sign test on the
  questions that differ gives p < 0.05. Otherwise it reads the text alone.

Result, 47 questions, 2026-12-28 (a throwaway script on `retrieval/index.py`; 43 right chunks are among
the 20 candidates, so 43 is the most a reranker can reach):

| Order of the 20 candidates | In the first 5 | First | MRR | First chunk is of another variant |
|---|---|---|---|---|
| hybrid search, no reranker | 32 | 11 | 0.40 | 11 |
| reranker on the text | 37 | 21 | 0.57 | 8 |
| reranker on the variant and the text | **43** | 34 | 0.80 | 1 |

In the first 5, 6 questions are found only with the variant and none only without it: p = 0.031.

## Alternatives

- The variant in the searched text: measured, loses two questions with both models (decision 0010).
- A filter by variant: needs the variant from the customer in every question; not measured.

## Consequences

- Every pair for the reranker is a little longer; the time of both goes to `make compare-search`.
- 6 questions that differ, all one way, is the least that gives p < 0.05. The first place says the same
  (14 against 1), but it was not the number that decides.
- Not covered: Allianz has the variant in the chapter title, Generali has no `variant` at all. Questions that
  do not name a variant are the older set, where it is a tie (30 and 29 of 41).
- 4 of the 47 right chunks are not among the 20 candidates. No reranker can find those.
