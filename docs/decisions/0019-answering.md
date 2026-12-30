# 0019 The model names its sentences first, and the answer streams once they are known

## Status

Accepted (2026-12-28): the owner chose Sonnet 5.6 with sentence numbers and our own fallback, after reading the
table, the costs and the lost questions. The backup model of point 3 was taken out by
[0023](0023-no-weak-backup.md).

## Context

A customer must not read an answer without a quote from the terms (docs/spec.md, M4). Streaming shows the text
while the model still writes, so the check has to come before the text. Four things were open: when the customer
sees the text, how the model gives its quotes, which model writes, and who changes the model when one fails.

How large systems do it, read on 2026-12-28:

- When the text is shown. [Amazon Bedrock Guardrails](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-streaming.html)
  by default "will buffer and apply the configured policies to one or more response chunks before the response is
  sent back to the user". [NVIDIA NeMo Guardrails](https://docs.nvidia.com/nemo/guardrails/latest/configure-guardrails/yaml-schema/streaming/output-rail-streaming.md)
  streams first by default and warns: "if a rail blocks the content, the user has already received the tokens".
  [Decagon](https://decagon.ai/blog/designing-layered-guardrails-for-reliable-ai-agents), agents for customer
  service, reviews every message before it is sent.
- How a model quotes. The [citations of the Claude API](https://platform.claude.com/docs/en/build-with-claude/citations)
  cut a document into sentences and take the quoted text from the document; the model only points. They exist only
  for Claude, and a citation comes after the words that it supports.
- Who changes the model. Intercom has [a routing layer of its own](https://fin.ai/research/fin-running-a-reliable-service-over-unreliable-parts/)
  for its agent Fin: the same model at another provider first, then another model. It calls LiteLLM "worth
  exploring", to have less code to maintain. Leaving a failing service alone for a while is the
  [circuit breaker](https://learn.microsoft.com/en-us/azure/architecture/patterns/circuit-breaker) pattern.

## Decision

1. **Quotes.** Every sentence of the passages has a number. The model writes the numbers first and then the answer,
   as JSON; [the fields keep the order of the schema](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules).
   Our code puts the text of the terms in (`answering/sentences.py`), so a quote cannot be made up. It works the
   same way for Claude and for the local backup.
2. **When.** The customer sees the first word only when the sentences are known. Then the answer streams.
3. **Model.** Claude Sonnet 5.6 with effort low. The backup is Bielik 7B through Ollama.
4. **Fallback.** Our own loop in `answering/answer.py`, not the router of LiteLLM, with a breaker in front of each
   model: after 3 failures in a row it is left alone for 30 seconds, then one question tries it, and the next one
   only after the time that the first words of that model may take.

## Evidence

All 137 golden questions, each with the five passages of the service's search. *Good* is the right quote when the
passages hold the answer (108 questions), and no answer when they do not: 15 that the terms do not answer and 14
whose answer the search did not find. More is better in the two columns after the name, less in the others.

| Way | good | right quote | answered without a basis | first words, s (median, p95) | USD per 1000 |
|---|---|---|---|---|---|
| Haiku, copied quotes (the start) | 128 of 137 | 103 of 108 | 4 of 29 | 5.1, 8.1 | 0.95 |
| Haiku, copied quotes, asked again | 127 of 137 | 102 of 108 | 4 of 29 | 4.9, 8.2 | 0.93 |
| Haiku, copied quotes, effort medium | 127 of 137 | 101 of 108 | 3 of 29 | 5.9, 9.1 | 1.07 |
| Haiku, copied quotes, no thinking | 120 of 137 | 101 of 108 | 10 of 29 | 1.3, 2.4 | 0.62 |
| Haiku, citations of the API | 125 of 137 | 103 of 108 | 7 of 29 | 2.8, 5.8 | 0.91 |
| Haiku, numbers | 123 of 137 | 101 of 108 | 7 of 29 | 3.5, 6.0 | 0.72 |
| Haiku, numbers, no thinking | 124 of 137 | 105 of 108 | 10 of 29 | 0.9, 1.6 | 0.54 |
| the same, and a sentence of doubt before the answer | 121 of 137 | 94 of 108 | 2 of 29 | 1.9, 2.7 | 0.59 |
| the same, and a second call that checks it | 92 of 137 | 67 of 108 | 4 of 29 | 2.5, 3.4 | 0.66 |
| Sonnet, copied quotes | 135 of 137 | 108 of 108 | 2 of 29 | 4.7, 8.1 | 16.32 |
| Sonnet, numbers | 133 of 137 | 107 of 108 | 3 of 29 | 2.6, 4.2 | 12.34 |

`experiments/copied.py`, `numbered.py`, `citations.py` and `careful.py`, 2026-12-28. The finished service is in
[`measurements.md`](../measurements.md) (`make compare-answers`).

- **Where the seconds go.** Haiku thinks before it writes, also with effort low: 2 to 5 seconds in 6 questions,
  against 0 to 2 for copying the quotes (`experiments/answer_timeline.py`).
- **Chance.** Haiku, asked twice, changed its mark on 7 questions. Sonnet, asked three times each way, on 2 with
  copied quotes and on 1 with numbers (`experiments/sonnet_again.py`).
- **Numbers or copied quotes for Sonnet.** Counting a question as good when two of three runs are: numbers gain
  none and lose 2, p = 0.5. For one of the two (q110) the answer is right and the quote too short for the mark; the
  other (q013) misleads the customer about driving abroad.
- **Sonnet or Haiku.** Sonnet with copied quotes is better than both runs of Haiku: 7 and 8 gained, 0 lost,
  p = 0.016 and 0.008. With numbers it was 7 and 8 gained, 2 lost, p = 0.18 and 0.11: not proven when the owner
  chose, who took numbers for the first words, 2.6 s instead of 5.1 s, at 13 times the price of that Haiku (17 times
  with the same prompt). In the finished service both models have the same prompt with numbers: 9 gained, 1 lost,
  p = 0.02, one run each. Sonnet asked again on 2026-12-29 with LiteLLM 1.114.3: 133 of 137, 9 gained, 2 lost, p = 0.065;
  on 2026-12-30 with the new cut: 134 of 137, 10 gained, 1 lost, p = 0.012, and with lines over a column or a page
  put together 9 gained, 1 lost, p = 0.021.
- **The form of address.** The rule was: the sentence in the prompt that asks for "ty" stays if fewer answers say "Pan"
  or "Pani" and the count of good ones is not worse with p < 0.05. Before it 30, 37 and 32 of 96 Polish answers did in
  the three runs, after it 0 of 96, with one more good answer than two of three runs before.
- **Four at once.** The script asks Claude four questions at once. One by one the first words of Sonnet came after
  2.55 s, four at once after 2.35 s (medians on the same 17 questions, from the traces, 2026-12-28).
- **Streaming.** Bielik on the owner's Mac answers 28 questions with the first words after 16.9 s and the end after
  25.2 s (medians), so the customer reads 8 seconds sooner. With Sonnet it is 0.1 s.
- **Fallback.** Two fake models, the first breaks off after a piece that the customer does not see
  (`experiments/router_or_loop.py`). The router of LiteLLM 1.114.2 raises an error, also with its setting for a
  break in mid-stream; our loop gives the answer of the second one.

**The order of events.** The rule was committed before the first run: the right quote on 108 questions, the
admission on 15, a tie goes to the cheaper model. By that rule Haiku would have won: 5 gained, 0 lost, p = 0.06. It
left the 14 questions whose answer the search missed out of the count, and reading them showed that they matter
most: Haiku without thinking answered 9 of them, and gave the victim of an
unknown driver the phone number of an insurer. The count over all
137 was fixed after those results and before the later ways. The owner heard this before deciding.

## Alternatives

- Haiku 5.5: 17 times cheaper with the same prompt. It stays in `make compare-answers`, and the choice is one line in `open_answerer`.
- Haiku without thinking: the fastest, and it answers without a basis three times as often as Sonnet.
- The router of LiteLLM: less code, and it has a breaker of its own, but see the evidence on fallback.
- A second provider of the same Sonnet (Amazon Bedrock, Google Cloud) before another model, as Intercom does:
  better than Bielik for a customer; it needs another account. Not built.

## Consequences

- LiteLLM 1.114.2 does not know `claude-sonnet-5-6`: it asks for JSON through a tool call, without the promise about
  the order, and counts the call as free. `answering/gateway.py` registers it with the data of Sonnet 5.5; remove
  that when an upgrade knows it.
- It does not know Bielik either, and after a reply it asked Ollama about it with two blocking requests: an Ollama
  that was silent for 8 seconds stopped the whole service for 16 seconds (2026-12-28). Bielik is registered too, so no such
  request is sent (`tests/unit/test_gateway.py`).
- Until decision 0023 Bielik on a laptop was a backup in name: 19 of 28 good, first words after 17 s; 18 of 28 in a run an hour before. M9 measures a larger one on a GPU.
- While Claude hangs, a customer waits until the deadline of 15 s, until three questions have failed. Then a consultant is
  offered at once (decision 0023; before it, Bielik answered after 17 s more).
- A reply that is stopped halfway has no price in its trace: a disputed sentence, a number that does not exist, a
  customer who left. The provider counts the tokens in the last piece of the stream.
- A sentence ends where a paragraph, a list item or a table row of the document does, and never at a comma inside one
  (changed on 2026-12-30; the rule and the reason are in [`spec.md`](../spec.md), M6, "The cut of the terms").
- Neighbouring sentences are one quote, unless they are on two pages: then two, each with its page.
- A quote is the text of the document in one piece. The title that decision 0010 puts in front of a chunk is left
  out: with it 420 of the 4846 quotes that can be given were not one piece, and 55 chunks have their title on an
  earlier page.
- "I can't find it" is not free of harm: it is also the reply to 11 questions that the terms do answer.
- The breaker is in the memory of one process. Several processes would each learn it for themselves.
- The marks look at the quote. Whether the words of the answer say what the quote says is measured in M9, by the judge of M6.
