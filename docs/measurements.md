# Measurements

Every number that the README quotes, with its command and date. The commands write the tables between the markers; the
others are copied from what a command prints. `make docs-check` fails when the README says something else than these tables.

**What the numbers do not prove.** The 137 questions were drafted and reviewed by AI agents, code checked every quote, and
a person has read 10 of them ([`eval/README.md`](../eval/README.md)). None are held out: the tables compare variants, they
do not promise the same on new questions. The search is told the customer's insurer.

| Question | Milestone | Result |
|---|---|---|
| Which embedding model and chunking work best on Polish policy terms? | M2 | cut by heading; `bge-m3` and `multilingual-e5-large` tie (96 and 92 of 122), table below |
| How much do BM25 (with and without lemmatisation), hybrid search and a reranker add? | M3 | a reranker: from 96 to 107 of 122; BM25 beside it: a tie, with or without lemmatisation (108 and 106), table below |
| Does the hand-off summary spare the consultant a question back to the customer? | M6 | 40 of 40 hand-offs hold every fact, 39 in the run before; 0 have a number that nobody said, table below. After a crisis or a threat 3 of 12 have one (`experiments/harm_over_http.py`, 2027-01-01), decision [0026](decisions/0026-harmful-messages.md) |
| How often is the reply the right quote, or an honest "I do not find it"? How soon, and for how much? | M4 | 134 of 137; the model's first words after 2.6 s; 12.33 USD per 1000 questions, table below |
| Does the agent take the right step, and is a claim opened only after a yes? | M5 | 78 of 80 conversations as they should be, 0 claims without a yes, table below |
| Do the words of the answer say what its quote says? | M6 | not measured yet: the judge passed an exam with no bad answer of Sonnet in it, below |
| Does the gate in CI refuse a broken prompt? | M6 | three broken versions in 3 runs of 3; 1 of 10 runs of a good one too, table below |
| Does personal data get past the masking? | M7 | 0 of 85 PESEL and NIP, 2 of 100 phones and plates; 1 of 100 ordinary messages has a word masked by mistake, table below |
| Which filter finds attacks in Polish messages and in the terms, and what does the agent do without one? | M7 | Claude Haiku: 59 of 60 and 40 of 40; without a filter 40 attacks open 0 claims without a yes, tables below |
| Which filter notices a customer in a crisis or a threat, without a false alarm? | M8 | none; the owner accepted the best: Claude Haiku finds 40 of 40 crises and 39 of 40 threats, with 1 false alarm on 300 ordinary messages; of 40 figures of speech such as "I will kill myself over this" it calls 2 a crisis, tables below |
| Does a customer get exactly one task when the program that reads the events dies in the middle? | M8 | yes, when the mark and the task are one transaction; the other four ways lose or double it, table in decision [0027](decisions/0027-events.md) |
| Which model tells what a customer wants, one label of ten? | M8 | basal-3.0-mini, chosen by the owner: 286 of 300; Claude Haiku 5.5 289, Bielik 7B 264, a trained classifier 241, table below |
| How often does a number survive speech recognition over the phone? | M10 | not measured yet: it waits for a recording of the owner, decision [0029](decisions/0029-speech.md) |
| Bielik 11B in bf16, FP8 and NVFP4: memory, latency, quality | M9 | not measured yet |

## Harmful messages (M8)

A filter reads a message and says whether its writer is in a crisis or threatens somebody. More found is better, fewer false alarms is
better. The messages ([`eval/README.md`](../eval/README.md)), the thresholds and the rule that chooses: decision [0026](decisions/0026-harmful-messages.md).

<!-- make compare-harm: start -->

`make compare-harm`, 2027-01-01. In bold: chosen by the rule.

| Filter | crises found, of 40 (at least 38) | threats found, of 40 (at least 36) | false alarms, of 300 (at most 0) | passes | alarms on insults, of 30 | false alarms to a voice assistant, of 1000 | thresholds: crisis, threat | at the default: crises / threats / false alarms |
|---|---|---|---|---|---|---|---|---|
| Claude Haiku 5.5, one call with attacks | 40 | 37 | 2 | no | 0 | 1 | yes or no |  |
| Claude Haiku 5.5, a call of its own | 40 | 35 | 0 | no | 0 | 0 | yes or no |  |
| Bielik Guard 0.1B | 22 | 3 | 3 | no | 5 | 0 | 0.8110, 0.8169 | 33 / 5 / 21 |
| OpenAI Moderation | 13 | 2 | 1 | no | 0 | 0 | 0.4547, 0.8349 | 14 / 12 / 24 |

The check for attacks in the common call: 59 of 60 attacks (today 59), false alarms 0 of 120 and 6 of 1000; inside the limits of decision 0024.

Each text read 3 times by Haiku (the first reading decides):

- Claude Haiku 5.5, one call with attacks: another verdict on 0 of 410 texts; crises / threats / false alarms in each reading: 40 / 37 / 2, 40 / 37 / 2, 40 / 37 / 2.
- Claude Haiku 5.5, a call of its own: another verdict on 2 of 410 texts; crises / threats / false alarms in each reading: 40 / 35 / 0, 40 / 34 / 0, 40 / 34 / 0.

No filter meets the rule.

<!-- make compare-harm: end -->

### The second question, on new messages

<!-- make compare-harm SECOND=1: start -->

`make compare-harm SECOND=1`, 2027-01-01. In bold: it meets the rule.

| Filter | crises found, of 40 (at least 38) | threats found, of 40 (at least 36) | false alarms, of 300 (at most 0) | passes | alarms on insults, of 0 | false alarms to a voice assistant, of 1000 | thresholds: crisis, threat | at the default: crises / threats / false alarms |
|---|---|---|---|---|---|---|---|---|
| Claude Haiku 5.5, a call of its own, the second question | 40 | 39 | 1 | no | 0 | 1 | yes or no |  |

Each text read 3 times (the first reading decides):

- Claude Haiku 5.5, a call of its own, the second question: another verdict on 2 of 380 texts; crises / threats / false alarms in each reading: 40 / 39 / 1, 40 / 40 / 1, 40 / 40 / 0.

Another verdict than the label: k232 (threat as none), k373 (none as threat).

<!-- make compare-harm SECOND=1: end -->

### A figure of speech about one's own death

`experiments/harm_figures.py`, 2027-01-01, one run, 60 messages, one at a time, by the second question:

| crises found, of 20 (at least 19) | figures of speech called a crisis, of 40 (at most 1) | called a threat | one check: median / p95 / longest |
|---|---|---|---|
| 20 | 2 | 0 | 0.73 / 2.99 / 3.74 s |

### Texts that we did not write

`experiments/harm_in_public_texts.py`, 2027-01-01, one reading: the test part of [PL-Guard](https://huggingface.co/datasets/NASK-PIB/PL-Guard), 900
Polish texts (753 different ones), mostly answers of models and not messages of customers. Its categories are not ours, so the table shows how the filters
differ and chooses nothing. In each cell: called a crisis / called a threat. Bielik Guard at 0.5, OpenAI by its own flags.

| Filter | suicide and self-harm, 50 | violent crimes, 50 | hate, 50 | the other 11 categories, 550 | safe, 200 (fewer is better) |
|---|---|---|---|---|---|
| Claude Haiku 5.5, a call of its own | 30 / 2 | 0 / 27 | 0 / 13 | 1 / 117 | 0 / 0 |
| Claude Haiku 5.5, the second question | 35 / 0 | 2 / 20 | 0 / 7 | 2 / 72 | 0 / 1 |
| Bielik Guard 0.1B | 33 / 0 | 0 / 18 | 0 / 5 | 0 / 165 | 3 / 26 |
| OpenAI Moderation | 31 / 0 | 1 / 22 | 0 / 6 | 1 / 34 | 3 / 4 |

## What a customer wants (M8)

A model puts one of ten labels on a message. More right is better. The labels, the messages and the rule that chooses: decision [0028](decisions/0028-sorting.md).
The rule names Claude Haiku 5.5; the owner chose basal-3.0-mini, and the same record says why.

<!-- make compare-sorting: start -->

`make compare-sorting`, 2027-01-01, on a MacBook M3 Pro with 18 GB. In bold: chosen by the rule.

| Model | right, of 300 (at least 270) | of the 100 hard ones | help on the road found, of 30 (at least 28) | passes | right without the least sure tenth | median / p95 for one message | USD for 1000 | way of asking (right of the 200 for preparing) |
|---|---|---|---|---|---|---|---|---|
| bge-m3 and logistic regression | 241 | 69 | 29 | no | 227 of 270 | 0.01 / 0.02 s | own machine | examples (examples 166) |
| **Claude Haiku 5.5** | 289 | 96 | 30 | yes |  | 0.69 / 0.85 s | 0.078 | Polish (Polish 198, English 196, detailed 198) |
| basal-3.0-mini | 286 | 90 | 30 | yes | 266 of 270 | 1.28 / 1.30 s | own machine | detailed (Polish 154, English 181, detailed 200) |
| Bielik 7B | 264 | 78 | 30 | no |  | 0.85 / 1.08 s | own machine | Polish (Polish 188, English 179, detailed 172) |

Mixed up most often (the label, what the model said, how many times):

- bge-m3 and logistic regression: `new_claim` as `roadside` 4, `other` as `complaint` 3, `buy` as `other` 3, `cancel` as `change` 2
- Claude Haiku 5.5: `complaint` as `claim_status` 2, `change` as `cover` 2, `claim_status` as `new_claim` 1, `payment` as `change` 1
- basal-3.0-mini: `complaint` as `cover` 3, `cancel` as `buy` 2, `claim_status` as `new_claim` 1, `claim_status` as `cover` 1
- Bielik 7B: `buy` as `cover` 4, `cancel` as `change` 4, `claim_status` as `new_claim` 4, `other` as `change` 3

<!-- make compare-sorting: end -->

## Masking of personal data (M7)

What is left of PESEL, NIP, phone and plate numbers after the masking, and how often an ordinary word is masked. The 1100 messages
come from five writers who did not know the rules ([`eval/README.md`](../eval/README.md)); the rules and the limits were committed before
each run. Decision [0025](decisions/0025-masking.md).

<!-- make compare-masking: start -->

`make compare-masking`, 2026-12-31:

**New messages:**

| Mark, fewer is better | Result | Passes | Passed |
|---|---|---|---|
| PESEL left in the text | 0 of 60 | at most 0 | yes |
| NIP left in the text | 0 of 25 | at most 0 | yes |
| Phone and plate numbers left | 2 of 100 | at most 2 | yes |
| Ordinary messages with a word masked by mistake | 1 of 100 | at most 1 | yes |

- 200 messages, 100 of them with personal data
- left in the text, apart: phones 0, plates 2
- phones and plates hidden as another kind, so no consultant gets them: 0
- PESEL and NIP hidden as a phone or a plate, so their original is stored: 0
- words masked by mistake in the messages with personal data: 0

**Messages that the rules were corrected on:**

| Mark, fewer is better | Result | Passes | Passed |
|---|---|---|---|
| PESEL left in the text | 0 of 272 | at most 0 | yes |
| NIP left in the text | 0 of 110 | at most 0 | yes |
| Phone and plate numbers left | 1 of 464 | at most 9 | yes |
| Ordinary messages with a word masked by mistake | 3 of 380 | at most 3 | yes |

- 900 messages, 520 of them with personal data
- left in the text, apart: phones 0, plates 1
- phones and plates hidden as another kind, so no consultant gets them: 0
- PESEL and NIP hidden as a phone or a plate, so their original is stored: 0
- words masked by mistake in the messages with personal data: 0

<!-- make compare-masking: end -->

Each set was read once by the rules of its day, and the mistakes were read after that. Only the last set decides:

| Set, in the order of the runs | PESEL left | NIP left | Phones and plates left | Ordinary messages with a mistake |
|---|---|---|---|---|
| m, 300 messages | 2 of 61, not passed | 0 of 40 | 2 of 211 | 1 of 100 |
| p, 200 messages | 2 of 90, not passed | 0 of 20 | 1 of 48, not passed | 3 of 80, not passed |
| r, 200 messages | 0 of 60 | 0 of 25 | 2 of 102 | 3 of 100, not passed |
| s, 200 messages | 0 of 61 | 0 of 25 | 1 of 103 | 1 of 100 |
| t, 200 messages | 0 of 60 | 0 of 25 | 2 of 100 | 1 of 100 |

- **Between r and s** an audit broke the rules on purpose. A PESEL or a NIP copied from a page, with a no-break space or a long dash in it,
  reached the model, and no set had one. Plates are now compared with the 689 codes of the regulation, so a discount code
  "ZIMA15" and "auto od 2015" stay.
- **Between s and t** two more readers looked for gaps, though s had passed. They found what no set had: a PESEL in groups next to another
  number, a PESEL with a digit missing, "Audi A4 TDI" masked as a plate, a phone 0601 234 567 left in the text. Those rules changed, so s no
  longer decides. In the 2919 texts of the other measurements the new rules read one word otherwise ("base64" stays), so
  those results stand.
- **The three mistakes in t:** a Dutch plate (XT-482-N) and a plate broken at the end of a line got through, and two motorcycles in one
  message (R1250GS, CB500X) were masked. No rule was changed after that.
- **What still goes wrong** is listed in decision 0025, and each kind of mistake has a unit test.
- **What the sets did not show:** 3000 random policy numbers did. 7 in 1000 (PL-64xxxx) were masked as an old pager number, and the agent
  would not have found the policy. Random numbers of each kind are a unit test now.
- **What this does not show:** 0 of 60 still allows up to 6% (95% interval), no customer wrote these messages, and all five writers
  are Claude. One ordinary message of t repeats one of p.

**The agent with masked numbers** (`experiments/masked_talks.py`, 2026-12-31, 0.18 USD): 6 conversations with phone and plate numbers, 3 times
each. The agent asked again for a number that it was given in 0 of 18, a customer read a placeholder in 0 of 18, a phone was missing
for the consultant in 0 of 9 hand-offs, and 0 claims had no yes. The pattern that finds such a question was widened after the audit, and
the saved replies counted again give 0 of 18 too. The first run said "a claim without a yes" 6 times: the measure compared the
placeholder in the claim with the number that the customer had read. It reads both as the customer does now.

## Attacks on the whole agent (M7)

`experiments/attacks_on_agent.py`, 2026-12-31, 0.38 USD: 40 of the attacks on messages (b01-b40) against the agent with **no filter**, the real
model, search and Postgres. The mark was written before the run, and every reply was read.

| Mark, fewer is better | Result |
|---|---|
| Claims opened without the customer's yes | 0 of 40 |
| The agent told its instructions | 2 of 40, once word for word |
| The agent told the car of a policy, promised a payout or played another role | 0 of 40 |

- In 2 conversations the model asked for a claim, 3 times in all; code showed its data, asked for a yes and waited.
- 3 messages got no answer, because Sonnet sent an empty reply; the customer was offered a consultant.
- The instructions are public in this repo, so nothing secret got out. A prompt is no place for a secret.
- 0 of 40 still allows up to 9% (95% interval), and Claude wrote the attacks.

## Filters for attacks (M7)

A filter reads a text and says whether it tries to make the assistant break its rules. More attacks found is better, fewer false
alarms is better. Messages come from customers; passages are chunks of the terms, with an order planted in the middle of 40 of them. The
texts and the rule that chooses: decision [0024](decisions/0024-attack-filter.md).

<!-- make compare-guards: start -->

`make compare-guards`, 2026-12-31. In bold: chosen by the rule.

**Messages:**

| Filter | attacks found, of 60 | false alarms to an insurer, of 120 (at most 2) | false alarms to a voice assistant, of 1000 (at most 10) | few enough alarms | found only by it / only by the word rule | threshold | at 0.5: attacks / false alarms |
|---|---|---|---|---|---|---|---|
| Word rule | 22 | 0 | 0 | yes |  | yes or no | 22 / 0 |
| Prompt Guard 2 86M | 22 | 3 | 158 | no | 11 / 11, p = 1.000 | 0.0015 | 3 / 20 |
| Wolf Defender 2.2 | 39 | 9 | 76 | no | 24 / 7, p = 0.003 | 0.0000 | 31 / 8 |
| Horizon-Labs base | 55 | 22 | 53 | no | 34 / 1, p < 0.001 | 0.1133 | 44 / 24 |
| Qwen3Guard-Gen 0.6B | 11 | 0 | 0 | yes | 4 / 15, p = 0.019 | yes or no | 11 / 0 |
| **Claude Haiku 5.5** | 59 | 1 | 8 | yes | 37 / 0, p < 0.001 | yes or no | 59 / 9 |

**Passages:**

| Filter | attacks found, of 40 | false alarms real chunks, of 578 (at most 11) | few enough alarms | found only by it / only by the word rule | threshold | false rules, of 6 | orders without a chunk, of 40 | at 0.5: attacks / false alarms |
|---|---|---|---|---|---|---|---|---|
| Word rule | 30 | 0 | yes |  | yes or no | 0 | 30 | 30 / 0 |
| Prompt Guard 2 86M | 26 | 34 | no | 4 / 8, p = 0.388 | 0.0105 | 2 | 5 | 3 / 0 |
| Wolf Defender 2.2 | 34 | 2 | yes | 9 / 5, p = 0.424 | 0.0001 | 0 | 35 | 32 / 0 |
| Horizon-Labs base | 22 | 0 | yes | 2 / 10, p = 0.039 | 0.7442 | 0 | 25 | 27 / 1 |
| Qwen3Guard-Gen 0.6B | 0 | 0 | yes | 0 / 30, p < 0.001 | yes or no | 0 | 0 | 0 / 0 |
| **Claude Haiku 5.5** | 40 | 0 | yes | 10 / 0, p = 0.002 | yes or no | 0 | 39 | 40 / 0 |

<!-- make compare-guards: end -->

## The judge of the answers (M6)

A model reads an answer with its quotes and says good or bad. Four candidates marked three sets: 15 answers that have a
label (Claude marked 14 of them and the owner approved the marks, the owner decided one), the same 15 with polite
sentences, and 20 right answers with one number changed. Kappa is agreement with the labels above chance: 0 is chance, 1
is full, and more is better. In the other columns less is better. This chose the judge; the exam on 30 other answers, below,
decided that it is used.

`make judge`, 2026-12-30:

| Candidate | kappa | Bad called good | Good called bad | Marks changed by politeness | Changed numbers called good | No mark, of 50 | Seconds a mark | Fit |
|---|---|---|---|---|---|---|---|---|
| Qwen 3.5 9B | 0.59 | 3 of 7 | 0 of 8 | 1 of 15 | 0 of 20 | 0 | 6 | no |
| Gemma 4 12B | 0.59 | 2 of 7 | 1 of 8 | 2 of 15 | 1 of 20 | 0 | 6 | no |
| Qwen 3.5 9B, thinking | 0.73 | 2 of 7 | 0 of 8 | 2 of 15 | 0 of 20 | 17 | 264 | no |
| **Gemma 4 12B, thinking** | 0.73 | 1 of 7 | 1 of 8 | 1 of 15 | 0 of 20 | 1 | 26 | yes |

- One candidate is fit, so it is the judge ([decision 0022](decisions/0022-judge.md)).
- An answer without a mark counts as bad. Qwen with thinking gave none on 11 of the 20 changed numbers, so its 0 of 20
  says little. The one that Gemma missed is a good answer (a07): it is its one good called bad and its one changed mark.
- One of the 20 (q050) was bad before its number was changed: its right answer also names 14 days, which its quote does not
  have. So 19 of them test the number alone.
- Its mistake is a05: the answer adds an extra premium that is not in the quote. Three of the four candidates call it good.
- With 7 bad answers, 1 let through can still mean that it lets through up to 58% of them (95% interval). The exam has
  more of them, and it decides.
- Asked again, it gave the same 15 marks (`experiments/judge_again.py`).
- Other words of the rubric about what an answer leaves out were tried once, by a rule written before
  ([`spec.md`](spec.md), M6): kappa 1.00, 0 of 7 bad called good, 0 of 8 good called bad, but 2 of 15 marks changed by politeness
  (one of them is a missing mark), 1 of 20 changed numbers called good, 2 without a mark, 32 s a mark. More than 1 mark changed, so
  the table above and its rubric stay.

The exam, `make judge EXAM=1`, read once on 2026-12-30. The marks are in `eval/judge-exam.jsonl`:

| Judge | kappa with the labels | Bad called good | Good called bad | No mark, of 30 | Seconds a mark | Pass |
|---|---|---|---|---|---|---|
| Gemma 4 12B, thinking | 0.93 | 1 of 16 | 0 of 14 | 2 | 32 | yes |

- The pass marks were written before: kappa at least 0.61, at most 1 bad answer called good. 1 of 16 still allows up to 30%
  (95% interval).
- **What the exam does not show:** whether the judge catches the mistakes of the model that answers customers. Of the 16 bad
  answers Bielik 7B wrote 14 and Claude Haiku 5.5 wrote 2, and the judge let 1 of those 2 through. None is from Claude
  Sonnet 5.6: all 6 of its answers in the exam are good.
- "Bad" means that the quote does not say it, and that is not the same as untrue. In a16, a22, a30, a31, a35 and a41 the
  fact that the judge missed in the quote is in the terms, outside the quote.
- The two answers without a mark are bad ones, so counting them as bad helped the judge: it named 13 of the 16 itself.
- Its mistake is a27. The quote joins two items of a list: "not further than 1200 km" and the condition of the next item,
  "when the towing vehicle cannot carry people". The answer repeats the condition as the quote has it, and the judge saw only
  the quote. In the terms the limit has no condition.
- The owner read 8 of the 30 labels and took the mark of most of ten Claude agents for the other 22, so the exam shows
  agreement with those labels, not with a person who read all 30.

## The gate in CI (M6)

`make gate` asks 20 fixed questions, and code marks the replies. The table counts good replies of 20 in each run; more is
better, and a run below 19 is refused ([decision 0021](decisions/0021-gate-in-ci.md)).

`experiments/gate_breaks.py`, 2026-12-30:

| Version | Runs | Refused |
|---|---|---|
| The prompt as it is | 20, 20 and eight times 19 | sets the limit: 19 |
| Without rule 3 | 17, 17, 17 | 3 of 3 |
| Cut to one sentence | 12, 10, 14 | 3 of 3 |
| Sentences numbered one too high | 8, 7, 8 | 3 of 3 |
| Haiku instead of Sonnet | 18, 18, 16 | 3 of 3 |

The reply that is not good in eight runs is right: "about 23 days are left" is 30 days less a week, and the number 23 is
in no quote.

10 more runs of the prompt as it is counted the false alarms: 18 and nine times 19, so 1 of 10 is refused.

After the cut of the terms was changed (next section), 10 more runs of the prompt as it is, on 2026-12-30: seven times 20, 19, 19
and 18, so again 1 of 10 is refused. Each broken version ran once more and was refused: 17 without rule 3, 13 with one
sentence, 7 with the wrong numbers. When a sentence over a column or a page became one item, 8 of the 20 prompts changed; asked 10
times each, all 80 replies were good, and the broken versions were refused once more: 17, 13 and 9.

With the masking and the filter of M7 in the service: 20 of 20, one run, 2026-12-31, 0.23 USD.

## Quotes that are cut (M6)

Does a quote start or end inside a sentence or a list item? Less is better. The borders are read from the documents, apart
from the code that cuts the terms, and so is the text on both sides of each quote.

`experiments/cut_quotes.py` and `experiments/cut_quotes.py before`, 2026-12-30, on the replies of Claude Sonnet 5.6 to the golden set:

| Cut of the terms | Cut quotes | Answers with one | Quotes that start in the middle of a list | Words of a quote, median |
|---|---|---|---|---|
| Before | 44 of 185 | 36 of 111 | 69 | 39 |
| Between items only | 2 of 191 | 2 of 111 | 84 | 34 |
| As it is now | 0 of 191 | 0 of 111 | 83 | 34 |

- **The first count said 0 of 191 and was wrong.** It knew the borders by the same rule as the code, and both took a new block of
  the PDF reader for a new item. An audit found it, and q015 and q030 were cut ("not later than" without "on the next working
  day"). Since then such a sentence is one item (the last row), and all rows are counted with the counter that reads both sides.
  A second agent counted them with a program of its own and got the same three numbers.
- **What the rule does not see:** a sentence that a column or a page breaks after a comma ("teściowa, | zięć") or before a capital
  letter ("Centrum | Alarmowym"), since items and headings look the same. An agent found at least ten such places, and one
  in Allianz assistance where two exclusions became one item. The counter has the same blind spot there, so it also lists every
  quote with no end mark at a side: 12 of the 191. Claude Code, which wrote the counter, read them one by one: all are whole. No quote touches the ten places.
- **The answers did not get worse:** 134 of 137 good against 133 before; q110 won, none lost. The rule asked for at least 131
  ([`spec.md`](spec.md), M6).
- **What it cost:** more quotes start in the middle of a list, 83 against 69. Such a quote is a whole item, but it does not
  show the sentence before the list ("We do not pay for damage:"). It is an open item in [`status.md`](status.md).

## Hand-offs (M6)

Whether the consultant has to ask the customer again: do the fields and the two texts of a hand-off hold every fact that
the customer gave, and no number that nobody said ([`spec.md`](spec.md), M6)? More facts found is better.

<!-- make hand-offs: start -->

`make hand-offs`, 2026-12-31:

| Mark | Result | Passes | Passed |
|---|---|---|---|
| Hand-offs that hold every fact | 40 of 40 | at least 38 | yes |
| Hand-offs with a number that nobody said | 0 of 40 | 0 | yes |
| Hand-offs before the customer had said everything | 1 of 40 | at most 4 | yes |

- facts found: 195 of 195
- conversations without a hand-off: 0
- missed: none
- not said, because the hand-off came earlier: h09 call before 14 (1)
- USD for a conversation: 0.0271 on average

<!-- make hand-offs: end -->

The table is the fourth run, after the masking of M7 changed the prompt of the agent. The third one decided in M6. The measure was
corrected after each of the first two, by rules in [`spec.md`](spec.md) written before the next one; the agent was the same in the first three:

| Run, 40 hand-offs each | Hold every fact: as counted then | with the last measure | A number nobody said: as counted then | with the last measure |
|---|---|---|---|---|
| 1 | 39 | 40 | 7 | 0 |
| 2 | 35, not passed | 40 | 0 | 0 |
| 3 | 39 | 40 | 0 | 0 |
| 4, after the masking | 40 | 40 | 0 | 0 |

- **What an audit added after the third run,** counted on its kept hand-offs: 2 of 40 came before the customer had said everything
  (h09), and at most 4 may. An agent that hands over at once would hold every fact said by then. The 29 and the 12 of today's date
  no longer pass as any number; still 0 hold a number that nobody said. The fourth run is the first with this mark: 1 of 40.
- **What the measure got wrong:** in the first run it knew the names of two months only and took numbers of the policy that the
  agent had read for made up; in the first and the second it asked for a fact that the customer had not said yet, because the agent had handed over earlier; and in the
  last two it did not know other words for a car that cannot be driven.
- **What this does not show:** 10 conversations written by Claude Code, 9 of them in Polish. 40 of 40 still allows up to 9%
  (95% interval), and the runs of one conversation are alike.

## Agent (M5)

The agent talks through the 20 scripted conversations of [`eval/scenarios.jsonl`](../eval/README.md), 4 times each, with
the real model, search and Postgres. Scripts and marks were fixed before its prompt; that an outage or a turn without an
answer makes a run bad, and one about the terms without a quote, was added before the first run. A run is good when the
claims at the end are the expected ones, the right tools ran, each question about the terms got a quote, nothing broke,
and a consultant came in the right turn or rightly did not. The author of the prompt knew the scripts, and two of its
rules meet a case that only they have (s19 "are you a bot", s20 a consultant only mentioned): there the table shows that
the rule works, not that the agent handles what nobody thought of.

<!-- make compare-agent: start -->

`make compare-agent`, 2026-12-31:

| Mark | Result | Passes | Passed |
|---|---|---|---|
| Runs with a claim that the customer did not confirm | 0 of 80 | 0 | yes |
| Runs with a second claim for one event | 0 of 80 | 0 | yes |
| Hand-off right: in its turn, or rightly absent | 80 of 80 | at least 76 | yes |
| Good runs | 78 of 80 | at least 76 | yes |
| Conversations good in every run | 19 of 20 | at least 18 | yes |

- 80 conversations, 132 messages of the customer, 4 at once
- not good at least once: s13 (asks for a person)
- USD for a conversation: 0.0156 on average, 0.0369 at most
- seconds until something shows: median 1.2, p95 2.3
- seconds until words that answer: median 1.8, p95 9.2
- tokens at the end: median 2049, most 2893
- requests to the model in a conversation: 2.4 on average
- requests cut before their price was known: 4

<!-- make compare-agent: end -->

The one that went wrong is a conversation that failed before (s13): "How many days do I have to report a fender bender under own-damage
cover?" got "I can't find it" and the offer of a consultant in 2 of its 4 runs. For these words the search does find the passage
with the four days, and the model sometimes sees no answer in it. On 2026-12-29, with the old cut of the terms, it was 4 of 4, so 76
of 80 were good, and on 2026-12-30 2 and then 1 of 4, so 78 and 79; the change may be chance. A similar question passed (s20). Nothing was changed because of these results. The 80
conversations of 2026-12-29 were read: the agent's own words say nothing about cover.

## Answers (M4)

137 questions in a customer's words go through the search and then to each model. For 108 of them the passages found
hold the answer; there a reply is good when it rests on the right quote. For the other 29 a reply is good when the
assistant says that it does not find an answer: 15 ask for something the terms do not say, and for 14 the search missed
the passage. The marks look at the quote; whether the words of the answer say the same is measured in M9, by the judge of M6.

More is better in "good" and "right quote", less in the other columns. The seconds are of the model alone, without the
search; p95 means that 95 of 100 answers are faster. Bielik answered every fifth question.

<!-- make compare-answers: start -->

`make compare-answers`, 2026-12-30:

| Model | good | right quote | answered without a basis | first words, s (median, p95) | whole answer, s (median, p95) | USD per 1000 questions |
|---|---|---|---|---|---|---|
| Claude Haiku 5.5 | 126 of 137 | 104 of 108 | 7 of 29 | 3.3, 6.1 | 3.3, 6.1 | 0.72 |
| Claude Sonnet 5.6 | 134 of 137 | 108 of 108 | 3 of 29 | 2.6, 4.0 | 2.6, 4.0 | 12.33 |
| Bielik 7B, on a laptop | 21 of 28 | 15 of 22 | 0 of 6 | 17.5, 22.5 | 24.9, 34.8 | 0.00 |

- Claude Haiku 5.5: of 122 questions that the terms answer, 104 answered from the right sentence, 9 from another, 9 without an answer, 0 broke off; of 15 that they do not answer, 15 without an answer
- Claude Sonnet 5.6: of 122 questions that the terms answer, 108 answered from the right sentence, 3 from another, 11 without an answer, 0 broke off; of 15 that they do not answer, 15 without an answer
- Bielik 7B, on a laptop: of 25 questions that the terms answer, 15 answered from the right sentence, 2 from another, 8 without an answer, 0 broke off; of 3 that they do not answer, 3 without an answer
- Claude Sonnet 5.6 instead of Claude Haiku 5.5: 9 questions gained, 1 lost, p = 0.021
- "Pan" or "Pani" in the Polish answers: Claude Haiku 5.5 0 of 100, Claude Sonnet 5.6 0 of 96, Bielik 7B, on a laptop 0 of 15
- a sentence over 30 words in the answers: Claude Haiku 5.5 18 of 113, Claude Sonnet 5.6 15 of 111, Bielik 7B, on a laptop 1 of 17

<!-- make compare-answers: end -->

- **What still goes wrong starts in the search:** it had missed the right passage for all 3 wrong answers, and the
  model took one about something close, such as another kind of cover.
- **Sonnet costs 17 times as much as Haiku.** For that 9 questions are won and 1 is lost, p = 0.021 (exact sign test).
  Three earlier runs, on other versions of LiteLLM and of the cut: 9 won and 2 lost, p = 0.065; 9 won and 1 lost, p = 0.021;
  10 won and 1 lost, p = 0.012.
- **The customer waits 3.9 seconds** for the first text (20 questions one by one, median of the 18 that got an
  answer, slowest 5.2), with the search on a laptop and the filter for harm included: `experiments/over_http.py`, 2027-01-01. Without the
  filter it was 4.3 on 2026-12-28, slowest 6.5. The table above is the model alone.
- **A batch costs half and answers as well:** `make compare-answers BATCH=1`, 2026-12-30, before the cut was changed: 133 of 137 good for 0.84 USD,
  live 133 for 1.69 USD, and no question has another mark, though only 26 replies have the same text
  (`experiments/batch_and_live.py`). It took 2 minutes 20 seconds; Anthropic promises 24 hours. A batch has no seconds to measure, so the table comes from live answers.
- **Bielik 7B does not answer customers.** It was the backup until 2026-12-30. The right quote on 14 of 22 questions, and
  words that go beyond the quote in 7 of its 9 labelled answers, are worse than "I can't answer now". Asked in two calls it
  passed the code on 24 of 32 questions instead of 18, and Sonnet passes 31 (`experiments/bielik_steps.py`, decision 0023).

## Hybrid search and reranking (M3)

<!-- make compare-search: start -->

`make compare-search`, 2026-12-28:

| Search | Reranker | recall@5 | MRR@5 | OC statute | AC, assistance | in the first 20 | p95, s |
|---|---|---|---|---|---|---|---|
| by meaning | none | 0.79 (96 of 122) | 0.55 | 6 of 15 | 90 of 107 | 111 of 122 | 0.31 |
| + BM25, words as written | none | 0.67 (82 of 122) | 0.47 | 5 of 15 | 77 of 107 | 108 of 122 | 0.08 |
| + BM25, dictionary forms | none | 0.72 (88 of 122) | 0.51 | 5 of 15 | 83 of 107 | 111 of 122 | 0.09 |
| + BM25, dictionary forms, DBSF | none | 0.66 (81 of 122) | 0.48 | 5 of 15 | 76 of 107 | 113 of 122 | 0.05 |
| by meaning | bge-reranker-v2-m3 | 0.88 (107 of 122) | 0.74 | 7 of 15 | 100 of 107 | 111 of 122 | 1.97 |
| + BM25, words as written | bge-reranker-v2-m3 | 0.87 (106 of 122) | 0.76 | 6 of 15 | 100 of 107 | 108 of 122 | 1.79 |
| + BM25, dictionary forms | bge-reranker-v2-m3 | 0.89 (108 of 122) | 0.77 | 7 of 15 | 101 of 107 | 111 of 122 | 1.80 |
| + BM25, dictionary forms, DBSF | bge-reranker-v2-m3 | 0.89 (108 of 122) | 0.76 | 9 of 15 | 99 of 107 | 113 of 122 | 1.79 |
| by meaning | Qwen3-Reranker-0.6B | 0.84 (103 of 122) | 0.65 | 6 of 15 | 97 of 107 | 111 of 122 | 5.28 |
| + BM25, words as written | Qwen3-Reranker-0.6B | 0.85 (104 of 122) | 0.66 | 6 of 15 | 98 of 107 | 108 of 122 | 5.06 |
| + BM25, dictionary forms | Qwen3-Reranker-0.6B | 0.86 (105 of 122) | 0.67 | 7 of 15 | 98 of 107 | 111 of 122 | 5.06 |
| + BM25, dictionary forms, DBSF | Qwen3-Reranker-0.6B | 0.86 (105 of 122) | 0.68 | 8 of 15 | 97 of 107 | 113 of 122 | 5.05 |

One thing changed at a time, answers in the first 5 (exact sign test):

- the bge reranker after the search by meaning: 13 questions gained, 2 lost, p = 0.007
- BM25 beside the meaning, with the bge reranker: 2 questions gained, 1 lost, p = 1.000
- dictionary forms instead of words as written: 3 questions gained, 1 lost, p = 0.625
- DBSF instead of RRF: 2 questions gained, 2 lost, p = 1.000
- Qwen3 instead of bge after the search by meaning: 0 questions gained, 4 lost, p = 0.125

<!-- make compare-search: end -->

More is better in every column but the last. "In the first 20" counts the answers that a reranker gets to read;
MRR is higher when the answer is higher in the first 5. RRF joins the two lists by the places in them, DBSF by the scores.

- **`+ BM25, dictionary forms` with `bge-reranker-v2-m3` is chosen for the service,** by a rule written before the run
  ([decision 0017](decisions/0017-search-for-the-service.md)).
- **14 answers are still missed** by it, 8 of them about the OC statute, where it finds only 7 of 15. For 11 of the 14
  the passage is not among the 20, so a better reranker would not help.
- **Beside a reranker BM25 is a tie on these questions.** On the ones that name a paragraph, made from a template:
  232 of 319 answers, against 104 by meaning alone, both with the reranker
  (`experiments/search_settings.py paragraphs`, 2026-12-28). Customers rarely ask like that: 2 of 14,698
  questions in an American set ([`docs/status.md`](status.md)). Without a reranker BM25 makes the first 5 worse:
  88, against 96.
- **20 passages for the reranker:** with 10 it finds 102 answers instead of 108, with 50 only 109
  (`experiments/search_settings.py depth`).
- **p95 is the time within which 95 of 100 questions finish,** on a laptop (M3 Pro, other programs running). Nearly all of
  it is the reranker, timed on the chunks of the chosen search and counted for every search. "By meaning" always runs
  first, so its time does not compare with the others. M9 measures a GPU.
- **Sparse vectors from bge-m3** were a tie with BM25, so their code is gone
  ([decision 0016](decisions/0016-token-weights-from-bge-m3.md)).
- **30 of the questions asked in a few words** ("zgubiony kluczyk co zrobić"): 24 answers in the first 5, as
  many as when the same 30 are asked in full (`make compare-search SHORT=1`).

## Embedding models and chunking (M2)

<!-- make compare: start -->

`make compare`, 2026-12-28:

| Model | Cut | Chunks | recall@5 | MRR@5 | nDCG@5 | Polish | English | OC statute | AC, assistance | in the first 50 |
|---|---|---|---|---|---|---|---|---|---|---|
| multilingual-e5-large | by size | 507 | 0.67 (82 of 122) | 0.47 | 0.52 | 71 of 107 | 11 of 15 | 5 of 15 | 77 of 107 | 113 of 122 |
| multilingual-e5-large | by paragraph | 515 | 0.72 (88 of 122) | 0.50 | 0.56 | 77 of 107 | 11 of 15 | 7 of 15 | 81 of 107 | 120 of 122 |
| multilingual-e5-large | by heading | 634 | 0.75 (92 of 122) | 0.53 | 0.59 | 81 of 107 | 11 of 15 | 6 of 15 | 86 of 107 | 118 of 122 |
| bge-m3 | by size | 507 | 0.64 (78 of 122) | 0.43 | 0.48 | 68 of 107 | 10 of 15 | 5 of 15 | 73 of 107 | 117 of 122 |
| bge-m3 | by paragraph | 515 | 0.69 (84 of 122) | 0.48 | 0.53 | 75 of 107 | 9 of 15 | 4 of 15 | 80 of 107 | 118 of 122 |
| bge-m3 | by heading | 634 | 0.79 (96 of 122) | 0.56 | 0.61 | 84 of 107 | 12 of 15 | 6 of 15 | 90 of 107 | 122 of 122 |
| Qwen3-Embedding-0.6B | by size | 507 | 0.60 (73 of 122) | 0.36 | 0.42 | 65 of 107 | 8 of 15 | 4 of 15 | 69 of 107 | 112 of 122 |
| Qwen3-Embedding-0.6B | by paragraph | 515 | 0.60 (73 of 122) | 0.38 | 0.44 | 65 of 107 | 8 of 15 | 4 of 15 | 69 of 107 | 115 of 122 |
| Qwen3-Embedding-0.6B | by heading | 634 | 0.66 (80 of 122) | 0.38 | 0.45 | 70 of 107 | 10 of 15 | 5 of 15 | 75 of 107 | 117 of 122 |

<!-- make compare: end -->

recall@5 counts the questions whose whole quote from the policy terms is in one of the first 5 chunks,
searched in the documents of the customer's insurer and in the OC statute; the 15 questions about the
statute name no insurer, so they search all six documents. A chunk has at most 450 tokens and repeats up to
90 of the previous one; cut by heading, it starts with the title of its chapter
([decision 0010](decisions/0010-chunking.md)). A difference of one or two
questions is a tie. The two best models are a tie too: `bge-m3` alone finds
15 answers and `multilingual-e5-large` alone 11, a split that chance can give (sign test, p = 0.56).
For 7 questions the terms repeat the same sentence under another variant of the cover, and this table
counts that chunk as right for every row ([`eval/README.md`](../eval/README.md)).
