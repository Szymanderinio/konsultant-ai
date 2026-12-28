# 0019 The model quotes first, and the answer streams once its quotes are checked

## Status

Proposed (2026-12-28): the rule, committed before the first run of `make compare-answers`. The result comes below
the rule.

## Context

A customer must not read an answer without a quote from the terms (docs/spec.md, M4). Streaming shows the text
while the model still writes, so the check has to come before the text. Three things are open: when the customer
sees the text, how the model gives its quotes, and which model writes.

When the text is shown, read on 2026-12-28:

- [Amazon Bedrock Guardrails](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-streaming.html), by
  default: "guardrails will buffer and apply the configured policies to one or more response chunks before the
  response is sent back to the user."
- [NVIDIA NeMo Guardrails](https://docs.nvidia.com/nemo/guardrails/latest/configure-guardrails/yaml-schema/streaming/output-rail-streaming.md),
  by default the other way round, with a warning: "if a rail blocks the content, the user has already received the
  tokens."
- [Decagon](https://decagon.ai/blog/designing-layered-guardrails-for-reliable-ai-agents), agents for customer
  service: "Before any generated message is sent to a customer, it's reviewed by our supervisor model."

How the model quotes:

- [Citations of the Claude API](https://platform.claude.com/docs/en/build-with-claude/citations): the API takes the
  quoted text from the document itself. A citation comes after the words that it supports, only Claude has them,
  and they do not work together with a JSON schema.
- A JSON schema: [required fields keep the order of the schema](https://platform.claude.com/docs/en/build-with-claude/structured-outputs/schema-rules),
  so `quotes` can come before `answer`. Our code then looks each quote up in its passage, word for word. It works
  the same way for the local Bielik, the backup when Claude does not answer.

LiteLLM 1.114.2 does not know `claude-sonnet-5-6`. It then asks for the JSON through a tool call, without the
promise about the order, and counts the call as free. Registered with the data of Sonnet 5.5 it sends the schema
(both requests printed on 2026-12-28).

## Decision

The rule, written before the run. All 137 golden questions go to each model with the five passages of the service's
search. An answer is right when:

- the passages hold the answer (108 questions): one of its quotes is the sentence that the golden set names;
- the terms do not say (15 questions): the model leaves its quotes empty.

The 14 questions whose answer the search did not find are shown apart, and read one by one. "Better" means more
questions gained than lost, with p < 0.05 in the exact sign test on the 123.

1. **Quotes.** Our JSON with the quotes first, unless the citations of the API are better on Haiku. The JSON has the
   start because the backup can do it too.
   **Added on 2026-12-28, during the first run, and each way before any question was asked in it.** In the first
   128 answers the first words came after 5 to 6 seconds. Two more ways can shorten that on Haiku:

   - Numbers: the model names the numbers of the sentences, and our code puts their text in
     (`experiments/numbered.py`). The citations of the Claude API work this way inside: they cut a document into
     sentences, and the quoted text "does not count toward your output tokens".
   - No thinking: Haiku thinks before it writes, also with effort low. In 6 questions that took 2 to 5 seconds, and
     copying the quotes 0 to 2 (`experiments/answer_timeline.py`).

   The start is copied quotes with thinking. Against it stand numbers, no thinking, and both together. Of the ways
   that lose no more questions than they gain, the one with the soonest first words at the median goes in, if it is
   at least 1 second sooner than the start. If a faster way loses more, but not with p < 0.05, the owner decides,
   with the lost questions read one by one. The quotes must not get longer than two times the copied ones at the
   median: a whole passage would hold every answer.
   **What the rule missed, added on 2026-12-28 after the results of these ways and before the two below.** It left
   the 14 questions whose answer the search did not find out of the count. Read one by one, they matter most: the
   right reaction there is "I do not find it", and Haiku without thinking answered 9 of them, some of the answers
   wrong. So the count is now over all 137: good is the right quote when the passages hold it (108), and no answer
   when they do not (15 + 14 = 29). In this count the ways above have: the start 128, numbers 123, no thinking 120,
   both 124, the citations of the API 125, effort medium 127, Sonnet 135.

   Two more ways can keep the speed and win the caution back (`experiments/careful.py`), both from Haiku without
   thinking and with numbers: *reasoned* writes one sentence on whether its sentences are about this very question,
   before the answer; *checked* has a second, short call read the question, the sentences and the answer. One of
   them goes in when it loses no more than it gains against the start in the new count, its first words come at
   least 1 second sooner at the median, and Sonnet is not better than it with p < 0.05.
   Neither went in: *reasoned* has 121 (6 gained, 13 lost), *checked* 92 (3 gained, 39 lost). What is left to try
   is Sonnet with numbers, written down before it was asked: every fifth question (28) for the time, against the
   copied quotes of Sonnet on the same questions. The first words came after 2.5 seconds instead of 5.0, with no
   question gained or lost, so the other 109 are asked too. Numbers go in for Sonnet when over all 137 they lose no
   more than they gain against its copied quotes, and the first words come at least 1 second sooner at the median.
   With one run per way chance is not visible: Haiku, asked a second time, had 127 instead of 128, and 7 questions
   changed their mark. Numbers lost 2 questions against the copied quotes of Sonnet and gained none, so by the rule
   the owner decided, on 2026-12-28: numbers, for the sooner first words. **Written before the next run:** both ways
   of Sonnet are asked twice more (`experiments/sonnet_again.py`), and a question is good for a way when at least
   two of its three runs are good. If the copied quotes are then better with p < 0.05, the choice goes back to the
   owner; otherwise numbers stay. They stay: 133, 133 and 134 of 137 against 135, 134 and 134; 0 gained and the
   same 2 lost.

   **Written before the run of the finished service** (`make compare-answers`). In 30 of its 97 Polish answers
   Sonnet said "Pan" or "Pani", and the spec wants the second person ("zgłoś"), so the prompt now says so. The new
   rule stays if fewer answers use the formal address and the count is not worse than that of the three runs above
   with p < 0.05.
2. **When.** No text before its quotes are checked, whatever the time. Then the answer is streamed if that saves the
   customer at least 1 second at the median, with Claude or with Bielik; otherwise it is sent whole, because a
   whole answer cannot break off in the middle. One second is
   [the limit for an uninterrupted flow of thought](https://www.nngroup.com/articles/response-times-3-important-limits/).
3. **Model.** Haiku 5.5 with effort low. Effort medium goes in if it is better than low. Sonnet 5.6, 20 times the
   price per token, goes in if it is better than the Haiku that is left. A tie does not show that two models are
   equally good: then the price decides.
4. Bielik answers every fifth question on the owner's Mac, for its time and its mistakes. It is the backup whatever
   the result.

These marks look at the quote. Whether the words of the answer say what the quote says is measured in M6.

## Alternatives

To be written with the result.

## Consequences

To be written with the result.
