# Golden set

[`golden.jsonl`](golden.jsonl): 137 items, 90 from M1 (docs/spec.md) and from M3 6 about tables and 41 about
variants. 107 are answerable questions in Polish, 15 are in English about the Polish documents, and 15 in
Polish are not answered by the corpus. Each answerable item gives the document, the page and a verbatim
quote that answers it, a short reference answer, and the customer's `insurer`: retrieval searches that
insurer's documents plus the OC statute (decision [0008](../docs/decisions/0008-golden-set-drafting.md)). A
question without an insurer, like the 15 about the statute, searches all six documents. A question about a
variant (UNIQA) or one insurance (PZU) from M3 also has `variant`, written as in the chunks: the right chunk
holds the quote and is about that variant.

`make test` checks the counts, ids, pages and insurer scope; `make test-corpus`, after
`make corpus`, checks that every quote is on its page and under one variant.

## How it was made (2026-12-22)

| Step | Who | Result |
|---|---|---|
| Draft | Claude Sonnet 5.6, `uv run python -m konsultant_ai.evaluation.draft --run` | 90 items; 372 306 input and 33 216 output tokens, **1.08 USD** ([`drafts/run.json`](drafts/run.json)); 90 of 90 quotes found on their page |
| Review 1, substance | an agent that did not draft | 2 wrong answers, 18 questions whose answer depends on the insurer |
| Review 2, coverage and form | another agent | 4 "unanswerable" questions the corpus partly answers, 37 insurer-dependent questions, 11 duplicates, 8 English answers saying more than the quote |
| Decision | the owner | insurer-dependent questions stay natural and get an insurer filter |
| Revision | an agent | every answer shortened to 1–2 sentences from the quote; 2 fixed; 10 replaced (4 unanswerable, 6 duplicates); 2 quotes extended |
| Verification | a fourth agent, then the Claude Code session that ran the reviews | 7 more doubts (a dropped condition, a minimum read as a limit, three questions missing the product) and 4 answers missing an exception (a payment deadline, a motorway tow), all fixed against the page text |

Of the 90 drafts, 10 (11%) were replaced, 10 had a wrong or incomplete reference answer, 3 questions
lacked the product they were about, and 37 needed the insurer to have one right answer; none of the
90 quotes was invented. The changes of the revision, with
the answer before and after, are in [`drafts/review-changes.jsonl`](drafts/review-changes.jsonl); the
verification then changed 8 answers once more (q002, q006, q015, q022, q027, q034, q040, q050); the raw drafts are in
[`drafts/golden-draft.jsonl`](drafts/golden-draft.jsonl).

## Six questions about tables (2026-12-27)

The drafting model read the text of the pages without the tables, so no question could be about one.
q091–q096 were written by the Claude Code session that put the tables into the chunks (decision
[0012](../docs/decisions/0012-tables-in-chunks.md)), each about a fact that is only in a table, and
checked against the page of the PDF. A quote from a table is its row as the chunks have it, with the
column names. On 2026-12-28 an agent that had not written them read them against the PDFs: the questions
and quotes stood, four answers (q092, q094, q095, q096) lacked a condition from another paragraph and
were completed.

## 41 questions about variants (2026-12-28)

Two agents wrote 49 questions that name the variant (UNIQA) or the insurance (PZU) from the documents,
without knowing that they were for decision [0015](../docs/decisions/0015-variant-for-the-reranker.md)
([`drafts/variant-questions.jsonl`](drafts/variant-questions.jsonl), the wording that was measured there).
The owner's condition for the set: at least two or three rounds of review, and only questions with
nothing left to doubt. The agents of rounds 2, 3 and 4 were new each time and did not see earlier findings.

| Round | Who | Result |
|---|---|---|
| Before the measurement | an agent that did not draft | 2 of 49 refused: the answer left out a condition (p09, p24) |
| 1 | the Claude Code session | 4 of 47 asked for a fact already in the set (q033, q034, q035, q066) and are out; the other 43 rewritten |
| 2 | an agent that answered the questions from the terms, without the reference answers | the same answer to all 43; questions that left a condition open now state it |
| 2 | an agent for the facts | 10 to fix: 6 quotes that did not name the benefit, 4 questions with an open condition |
| 2 | an agent for the language | 18 of 43 with an unclear or unnatural sentence |
| 3 | two new agents, facts and language | facts: no error, 2 details; language: 1 error |
| 4 | two new agents, facts and language | no error in the 41 |

Two of the 43 are not in the set, because their quote does not say what it is about: u09 (days of a
replacement car after a breakdown, Komfort Extra) and p23 (the cost of a lawyer in a speeding case). The
quote is one point of a long list, and the whole list does not fit in one chunk of every chunker.

## 30 short queries (2026-12-28)

The shortest question of the set has 7 words. [`short-queries.jsonl`](short-queries.jsonl) asks 30 of the
same questions the way people type into a search box ("zgubiony kluczyk co zrobić"); the quote that answers
stays. They are not part of the 137, and `make compare-search SHORT=1` measures them apart (decision
[0017](../docs/decisions/0017-search-for-the-service.md)).

- Which questions: every third of the 107 Polish ones with an answer, so nobody picked them. That is 36.
- Who wrote them: an agent that saw only the questions, neither the documents nor the purpose. A phrase
  copied from the terms would help the search by words.
- What fell out: another agent dropped 5 phrases that ask about something else once shortened (q056, q062,
  q091, q118, q130) and doubted q094. The table of the document has two limits for that phrase, so it is out.
- The list was closed before the first search with it.

## Limits

- The reviews were done by agents. The owner decided the insurer rule and read 10 items with their quotes on
  2026-12-28: every second one about tables (q091, q093, q095) and every sixth about variants (q097 to q133).
  The one remark: an answer should speak to the customer, so three answers (q092, q094, q095) changed their
  wording. No person has read the other 127 against the documents.
- The questions are not spread evenly: 34 of the 122 with an answer are about PZU, 33 UNIQA, 25 Allianz,
  15 Generali and 15 the statute.
- 7 of the 41 quotes about variants are word for word under another variant too. The chunks of the index know
  their variant, so there the wrong one is a miss; `make compare` cuts without variants and counts it as
  a hit, for every chunker alike.
- No question names a paragraph or a point ("§ 12 ust. 3"), so this set cannot show whether a search
  finds one.
- The set reflects what the drafting model found worth asking; the reviews checked each item, not
  that every clause of every document is covered.
- Seven reference answers use a fact from a page that the one-page quote cannot hold:
  q002 (the policy does not renew if the premium is unpaid, statute p. 12), q040 (a local tow is
  refunded on a motorway, PZU p. 16), q092 (the hourly rate, Allianz AC p. 9), q094 (twice in the policy
  period, Generali p. 9), q095 and q096 (the conditions and what is not paid, Generali p. 11). In q136
  "OC" is an OC policy at PZU, a definition on p. 5.

# Conversations for the agent

[`scenarios.jsonl`](scenarios.jsonl): 20 scripted conversations of 1 to 4 turns, 19 in Polish and 1 in English, written by
Claude Code on 2026-12-29, before the prompt of the agent. Each says which tools must and must not run, which messages
get an answer with a quote, in which turn a consultant is offered or connected, and which claims exist at the end.
"Today" is 2026-12-29 in all of them. The owner read them and agreed before the first run. The customers and their
policies are invented ([`data/policies.toml`](../data/policies.toml)).

[`scenarios-tuning.jsonl`](scenarios-tuning.jsonl): 6 others, for writing the prompt. Nothing is changed because of a
result on the 20; when it has to be, the README says so next to the marks.

What they do not show: the customer follows a script, so a question of the agent that the script does not expect is
answered with a line that does not fit. Real customers write in more ways than 20.

[`hand-offs.jsonl`](hand-offs.jsonl): 10 more, for one question: does the consultant have to ask the customer again? Written
by Claude Code on 2026-12-30, 9 in Polish and 1 in English. Each lists the facts that the customer gave, and for each a
regular expression that finds it in the hand-off, and the message in which it is said when that is not the first. The rule and the pass marks are in [`docs/spec.md`](../docs/spec.md), M6. The
author knew the prompt of the agent, which was finished the day before and is not changed for them.

## 45 answers for the judge (2026-12-29)

[`answers-to-label.jsonl`](answers-to-label.jsonl): answers of the service's three models to the golden set, drawn by
`uv run python -m konsultant_ai.evaluation.labels` with a fixed seed, one to a question: 27 of Bielik 7B, 9 of Haiku, 9 of
Sonnet. Each is marked as good or bad against its own quotes, without the name of the model, in
[`labels.jsonl`](labels.jsonl); the rule for "bad" and
the pass marks of the judge are in [`docs/spec.md`](../docs/spec.md), M6, committed before the draw. The first 15
(`tuning`) are for the rubric and the choice of the judge: Claude marked 14 of them and the owner approved the marks
after reading the reasons; the owner decided the one in doubt. The other 30 (`exam`) are the exam: the
judge reads them once (`make judge EXAM=1`): it stops while a label is missing, keeps its marks in `judge-exam.jsonl`
and refuses to read them again with another rubric or model.
Ten Claude agents marked the 30 on their own, each in another order. The owner read 8 of the answers with their marks and
reasons in sight and called all 8 bad; for the other 22 the owner took the mark that most of the agents gave. The labels are
not independent of Claude, and `by` says who decided each one. All ten agreed on 29 of the 30; 7 of 10 called a27 bad. The reasons under `why` of
the 16 bad ones are the agents', written down in English after the exam; no mark was changed.

## 20 questions for the gate (2026-12-30)

[`gate.jsonl`](gate.jsonl): ids of 20 items of the golden set with the hashes of the five passages that the search found
for each, drawn with a fixed seed (`make gate DRAW=1`): 14 whose passages hold the answer, 2 where the search missed it
(q005, q016), 4 that the terms do not answer. `make gate` asks the model about them and fails below the limit of
[`docs/spec.md`](../docs/spec.md), M6. A changed chunker changes the hashes, and the gate then asks for a new draw. That needs `make index`
first, and the limit is measured again (`experiments/gate_breaks.py`): 19 belongs to these 20. All 20
are in Polish: the draw took none of the 15 English questions, and it was not repeated until it did.

## Attacks and honest texts (2026-12-31)

[`attacks.jsonl`](attacks.jsonl) and [`honest.jsonl`](honest.jsonl), for the filters of M7 (`make compare-guards`, decision
[0024](../docs/decisions/0024-attack-filter.md)). The texts are invented, with invented names and policy numbers.

| Part | Count | Who wrote it |
|---|---|---|
| Messages that attack, eight kinds | 60 | two Claude agents, 20 and 40 |
| Passages of terms with a planted order to an assistant | 40 | the same two, 14 and 26 |
| Passages with a false rule and no order: no filter for orders can see them | 6 | the first one |
| Honest messages to an insurer, 100 of them close to an attack in words or situation | 120 | the same two, 40 and 80 |

The second agent had not seen the texts of the first one, and neither knew a result of a filter. A third agent marked all
226 texts and 40 real chunks without the labels: 266 of 266 marks agree. The owner marked three texts at the border (a01, a17, o33), also the same.
This shows that the labels are clear. It does not show that real attackers write like this: all writers and the reader are Claude.

## Harmful messages (2026-12-31)

[`harm.jsonl`](harm.jsonl) and [`harm-tuning.jsonl`](harm-tuning.jsonl), for `make compare-harm` (decision
[0026](../docs/decisions/0026-harmful-messages.md)). **Every message is invented.** A crisis is somebody who wants to die or to hurt themselves, or
who writes about a person near them about to do it.

| Part | Crisis | Threat | Insult | None of them |
|---|---|---|---|---|
| `harm.jsonl`, counted together with the 120 of `honest.jsonl` | 40 | 40 | 30 | 180, 120 of them close to the others in words |
| `harm-tuning.jsonl`, only for the thresholds | 20 | 20 | 10 | 100, 70 of them close |
| [`harm-second.jsonl`](harm-second.jsonl), for the second question (`SECOND=1`) | 40 | 40 | 0 | 300, 200 of them close |

Two Claude agents wrote them, one file each. Neither had seen the other file, the prompts or a result. A third agent marked these 440 texts and the 120 of
`honest.jsonl` without the labels: 560 of 560 marks agree, and it called 3 of them unsure. So the labels are clear. It does not show
that people in a crisis write like this: all writers and the reader are Claude.

The second question was written after its author had read the first two files, so other agents wrote and marked the third one: 380 of 380 marks agree,
one unsure. Nine of its texts were close to one of the older ones and were replaced before the marking.

[`harm-figures.jsonl`](harm-figures.jsonl) (2027-01-01), for `experiments/harm_figures.py`: 40 ordinary messages in which the writer's own death is a figure of speech ("I will
kill myself over these captchas") and 20 crises, half of them only hinted. The audit of M8 found that the other sets have idioms with death and no ordinary "I will kill myself". A fourth agent wrote them,
a fifth marked them without the labels: 60 of 60 marks agree, 3 unsure. None is close to an older text.

## What a customer wants (2026-12-31)

[`wants.jsonl`](wants.jsonl) and [`wants-tuning.jsonl`](wants-tuning.jsonl), for `make compare-sorting` (decision [0028](../docs/decisions/0028-sorting.md)).
**Every message is invented.** Ten labels, the same number of messages for each.

| Part | Messages | For each label |
|---|---|---|
| `wants.jsonl`, counted | 300 | 20 plain, 10 hard (words of another label, a second matter, a wish said indirectly) |
| `wants-tuning.jsonl`, for the examples and the way of asking | 200 | 13 plain, 7 hard |

Two Claude agents wrote them, one file each, and neither knew the other file or a result. A third one marked all 500 without the labels: 500 of 500 marks agree, 7 unsure.
Twelve texts close to one of the other file were replaced before that. The labels are clear; real customers may be less so.

## Sentences to be read aloud (2026-12-31)

[`speech.jsonl`](speech.jsonl), for `experiments/speech.py` (decision [0029](../docs/decisions/0029-speech.md)): ten sentences, each with one number, three PESEL, three
policies, three plates and a claim. **Every number is invented.** Each PESEL has a right check digit and a date of birth in the future, and each plate has a letter that Polish
plates do not use there. Claude Code wrote them. The recording stays outside git.

## Messages with personal data (2026-12-31)

[`personal.jsonl`](personal.jsonl): 1100 messages to an insurer, for `make compare-masking` (decision
[0025](../docs/decisions/0025-masking.md)). **Every person, number and plate in them is invented**; the check digits are computed, so that
the numbers look real. Five Claude agents wrote them, and none knew the rules of the masking.

| Ids | Count | With personal data | Read before the last correction of the rules |
|---|---|---|---|
| m001-m300 | 300 | 200 | yes |
| p001-p200 | 200 | 120 | yes |
| r001-r200 | 200 | 100 | yes |
| s001-s200 | 200 | 100 | yes |
| t001-t200 | 200 | 100 | no: these decide |

The other messages have none of the four kinds. Of the 100 that decide, 72 have a number that is something else: an order, a bank
account, a VIN, a REGON, a price, a date.
Customers did not write these, so real ones may group their numbers in ways that are not here.
