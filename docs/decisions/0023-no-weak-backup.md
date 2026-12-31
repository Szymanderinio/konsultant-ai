# 0023 When Claude fails, a consultant answers, not a weaker model

## Status

Accepted (2026-12-30): the owner read answers of Bielik next to their quotes while labelling and chose the consultant. The
owner then asked why Bielik fails and whether it was only badly prepared, and after the result below confirmed the choice.
Since 2026-12-31 point 3 is only about sorting: Bielik Guard is not tried for harmful text ([`spec.md`](../spec.md), M8).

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
3. Bielik does not answer customers. It is tried where a model picks from a closed list: sorting what a customer wants
   and its relative Bielik Guard for harmful text (both M8). Neither was measured then.

## Evidence

| Model | Right quote, of the questions whose passages hold the answer | Labelled answers that are bad |
|---|---|---|
| Claude Sonnet 5.6 | 107 of 108 | 0 of 3 |
| Bielik 7B, on a laptop | 13 of 22 | 7 of 9 |

The quotes: `make compare-answers`, 2026-12-29, before the cut of the terms was changed. The labels: the 15 of `eval/labels.jsonl` that are not the exam, by
`experiments/labels_by_model.py`. The first words of Bielik come after 16.9 s (median).

**Why it failed.** The 7 bad answers, read one by one: in 5 the words are in a sentence that it read and did not name, and in
2 it misread the text. So it was asked in two calls: one names the sentences, the next one sees only those and writes, as
[Command R](https://huggingface.co/CohereForAI/c4ai-command-r-35b) does. `experiments/bielik_steps.py`, 32 golden questions that are
neither in the judge's exam nor in the gate, more is better:

| Way | Passes the code | Right quote, where the passages hold the answer |
|---|---|---|
| Bielik 7B, one call | 18 of 32 | 16 of 26 |
| Bielik 7B, two calls | 24 of 32 | 22 of 26 |
| Claude Haiku 5.5, one call | 30 of 32 | 25 of 26 |
| Claude Sonnet 5.6, one call | 31 of 32 | 26 of 26 |

Two calls named the right sentence more often: 22 times instead of 16. Two kinds of mistakes stay. About a theft in Ukraine it named
only the end of the sentence, "unless the policy says otherwise", and wrote that the theft may be covered, while the terms
exclude it; the code passed that answer. And on 2 questions it wrote an answer that the passages do not hold.

## Consequences

- When Claude is down, nobody gets an answer about the terms from the assistant. Its other steps had no backup before either.
- While Claude hangs, a customer waits at most 15 s for that offer instead of 15 s and then Bielik. After three failures it
  comes at once.
- Ollama is no longer needed to run the service, only for `make compare-answers` and `make judge`.

## Alternatives

- **Sonnet at another vendor** (Amazon Bedrock, Google Cloud): the best for a customer, and the first thing to add for real
  traffic. It needs another account and its own check of the structured output.
- **Haiku 5.5:** the same vendor, so it fails together with Sonnet when the whole API is down.
- **Bielik 11B, or 7B in two calls and tuned further:** not tried. 24 of 32 is far from the 19 of 20 that the gate asks of the
  main model, and a consultant is a safe answer to an outage.
- **Bielik with a judge in front of the customer:** the judge needs 26 s an answer on the same laptop (decision 0022).
