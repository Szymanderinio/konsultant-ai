# 0028 What a customer wants: sorting messages into a closed list

## Status

Accepted (2027-01-01): the owner chose basal-3.0-mini from the results below, where the rule named Claude Haiku 5.5. Proposed on 2026-12-31, before any
message and before any model ran, except the third way of asking (below).

## Context

A message goes to the right group of people, and a report says what customers ask about, only when each message has a label. Today a hand-off has
the wish of the customer as free text.

How others do it, read on 2026-12-31:

- [Zendesk](https://support.zendesk.com/hc/en-us/articles/5201262314266) labels every new ticket with a topic, the sentiment and the language, each with
  a confidence. Its advice: decide whether every ticket of a topic goes to a group, or only those with a high confidence.
- [16 decision models, seven LLMs and two trained classifiers](https://arxiv.org/pdf/2611.35810) on one question about messages to a chatbot: Claude Haiku
  5.5 got F1 0.90 in 0.95 s, the best decision models 0.93 to 0.95 in 0.26 to 0.60 s, and logistic regression on sentence embeddings 0.65 in 9 ms. basal
  is such a decision model and was not among them.
- [Intent detection on two public sets](https://arxiv.org/pdf/2608.20371): a trained classifier can match an LLM when it has labelled examples.

**The list** comes from the contact pages of seven insurers, read on the same day:
[Compensa](https://www.compensa.pl/kontakt/), [Generali](https://www.generali.pl/dla-ciebie/kontakt), [LINK4](https://www.link4.pl/kontakt), [PZU](https://www.pzu.pl/kontakt-i-pomoc),
[UNIQA](https://www.uniqa.pl/kontakt/), [Warta](https://www.warta.pl/kontakt/) and [Allianz](https://www.allianz.pl/pl_PL/dla-ciebie/szkody-i-obsluga/kontakt.html).

| Label | What the customer wants |
|---|---|
| `roadside` | Help now: a tow truck, a flat battery, a car that does not drive |
| `new_claim` | To report damage, a theft or an accident |
| `claim_status` | To know what happens with a claim that is already reported, with its valuation or payout |
| `cover` | To know what a policy or the terms cover |
| `buy` | To buy or renew a policy, a price, a discount |
| `payment` | To pay, a missing or double payment, instalments, a refund |
| `change` | A new address, owner or registration number, a correction, a document or a certificate |
| `cancel` | To end a policy |
| `complaint` | To complain about the service or appeal against a decision |
| `other` | None of these |

When a message has two matters, `roadside` comes first, then the one that the customer asks to have done.

**The candidates**

| Candidate | Why | License, price |
|---|---|---|
| [basal-3.0-mini](https://huggingface.co/Remek/basal-3.0-mini-MLX-8bit), 8-bit for Apple Silicon | made for typed decisions in Polish, on Bielik 4.5B; its authors measured 99.6% of the same answers as the full model | Apache-2.0, own machine |
| Bielik 7B (`bielik-minitron-7B-v3.0-instruct`, Q4_K_M) in Ollama with a JSON schema | a Polish model that could not answer customers (0023); a closed list is easier | Apache-2.0, own machine |
| Claude Haiku 5.5 with a JSON schema | already reads every message | 0.10 and 0.50 USD for a million tokens |
| `bge-m3`, which the search already runs, and logistic regression of [scikit-learn](https://pypistats.org/packages/scikit-learn) | the usual cheap way: 232 million downloads a month, milliseconds, but it needs labelled examples | MIT and BSD, own machine |

## Decision

What the measurement chooses, for a label beside the conversation. It does not steer the agent: that stays with decision 0020.

**The messages.** Written after this record by two Claude agents that do not know each other's texts, a prompt or a result.

- To count: 300, 30 of each label, 10 of the 30 hard (words of another label, or a second matter).
- To prepare: 200, 20 of each label. The regression learns from them. For each of the three other models they choose between at most three
  ways of asking; nobody tunes on the 300.

An agent marks all 500 without the labels first. A text with two different marks is replaced or goes to the owner, before the run.

The third way, with longer descriptions, was added after basal had read the 300 with the second one (254 right). It was written from its mistakes on the
200 only: 19, and all of them under `other`, whose description was "none of these". In the third way it says "nothing to do with insurance" and gives
examples. The 200 decide again which way is used, for every model; when two ways are equal, the first.

**Who passes:** at least 270 of 300 right (90%), and at least 28 of the 30 of `roadside` found, because that customer is waiting on a road.

**Who is chosen:** the most right answers of those that pass. When the difference to a simpler one has p >= 0.05 in a two-sided sign test, the
simpler one: regression, then Haiku, then basal, then Bielik (the first two need no new server).

**A reply without a label of the list** counts as a mistake. Only basal ends the run then: its server promises a label.

**Reported:** the time of one message, median and p95 (for Haiku of the first 100, repeated requests included), one at a time on the laptop of the owner (M3 Pro); the price of 1000 messages; for the models
that give a probability, how many messages are right when the least sure tenth goes to a person.

## Evidence

`make compare-sorting`, 2027-01-01 ([table](../measurements.md#what-a-customer-wants-m8)). Right answers of 300; the mark is 270.

| Model | Right | Of the 100 hard ones | Help on the road, of 30 | One message, median | Passes |
|---|---|---|---|---|---|
| **Claude Haiku 5.5** | 289 | 96 | 30 | 0.69 s | yes |
| basal-3.0-mini | 286 | 90 | 30 | 1.28 s | yes |
| Bielik 7B | 264 | 78 | 30 | 0.85 s | no |
| `bge-m3` and logistic regression | 241 | 69 | 29 | 0.01 s | no |

The rule chooses Haiku: the most right answers, and nothing new to run. It costs 0.08 USD for 1000 messages.

- **basal is level with it on this set** (3 messages of 300), and it is the one to take when messages must not leave the company. It also says how
  sure it is: without the least sure tenth it has 266 of 270.
- **What a label says decides for basal:** 254 with short descriptions (a run that this repository does not keep), 286 with longer ones. Haiku had 198 of the 200 either way, and
  Bielik 7B got worse with the longer ones, 172 against 188.
- **Its 286 is not as clean as the other numbers:** the longer descriptions came after basal had read the 300 once, although they were written from the 200.
- **Messages that look like the prepared ones do not decide it.** Six of the 300 share more than half of their pieces of four letters with one of the
  200. Without them the four have 283, 280, 258 and 235 of 294, and the same two pass.
- **The seconds** are from a laptop for basal and Bielik, and over the network for Haiku. On a server with an NVIDIA card basal would be faster; not measured.

**The owner chose basal.** Of the 300 messages 12 were right only with Haiku and 9 only with basal (p = 0.66), so this set shows no difference between them.

- For it: it is made for such decisions in Polish, the messages stay on our machine, and it says how sure it is.
- Against it: a server of its own with a model of 5.2 GB, 1.28 s instead of 0.69 s on the laptop, and few users (325 downloads in 30 days, read on 2026-12-31).
- What was measured is the 8-bit version for Apple Silicon. The version for an NVIDIA card reads the same 300 in M9, under the same marks (270, and
  28 of 30), before anything is built on it.

Nothing is built into the service yet. The label has no reader before M11, which shows the topics of the conversations.

## Alternatives

- **The model of the agent fills a field when it hands off:** it costs nothing more and needs no new part, but it labels only the conversations
  that are handed off, and only after the agent has read them. For those it stays the first thing to try.
- **A Polish encoder such as HerBERT, trained on our messages:** needs far more labelled messages than 200, and nobody has labelled real ones.

## Consequences

- One label for one message: a customer with two matters loses the second one.
- The messages are written by Claude, so Haiku may find them easier than those of people.
