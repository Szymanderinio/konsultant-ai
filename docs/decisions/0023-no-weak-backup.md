# 0023 When Claude fails, a consultant answers, not a weaker model

## Status

Accepted (2026-12-30): the owner read answers of Bielik next to their quotes while labelling and chose the consultant.

## Context

Decision 0019 asked Bielik 7B on the laptop when Claude failed. It was called a backup in name then, because only its quotes
had been counted. The labels of M6 also look at the words of the answer.

How others do it, read on 2026-12-30: [Intercom](https://fin.ai/research/fin-running-a-reliable-service-over-unreliable-parts/)
moves a request to another vendor of the same model first. When every vendor of that model fails, it goes to "a similarly
capable" model.

## Decision

1. The service has one answering model. When it fails, the customer is offered a consultant, as at any other failure.
2. The loop that asks the next model, and the breaker in front of each, stay (decision 0019). A backup is one more item in
   the list in `open_answerer`.
3. Bielik 11B on a GPU is measured in M9. It becomes the backup only when it passes a mark that is written before the run.

## Evidence

| Model | Right quote, of the questions whose passages hold the answer | Labelled answers that are bad |
|---|---|---|
| Claude Sonnet 5.6 | 107 of 108 | 0 of 3 |
| Bielik 7B, on a laptop | 13 of 22 | 7 of 9 |

The quotes: `make compare-answers`. The labels: the 15 of `eval/labels.jsonl` that are not the exam, by
`experiments/labels_by_model.py`. The first words of Bielik come after 16.9 s (median).

## Consequences

- When Claude is down, nobody gets an answer about the terms from the assistant. Its other steps had no backup before either.
- While Claude hangs, a customer waits at most 15 s for that offer instead of 15 s and then Bielik. After three failures it
  comes at once.
- Ollama is no longer needed to run the service, only for `make compare-answers` and `make judge`.

## Alternatives

- **Sonnet at another vendor** (Amazon Bedrock, Google Cloud): the best for a customer, and the first thing to add for real
  traffic. It needs another account and its own check of the structured output.
- **Haiku 5.5:** the same vendor, so it fails together with Sonnet when the whole API is down.
- **Bielik with a judge in front of the customer:** the judge needs 26 s an answer on the same laptop (decision 0022).
