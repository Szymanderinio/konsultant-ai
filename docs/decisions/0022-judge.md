# 0022 The judge of the answers: Gemma 4 12B with thinking, on the laptop

## Status

Proposed (2026-12-30).

## Context

Code can check that a number of an answer is in its quote. It cannot check that the words say the same: "unless agreed
otherwise" and "unless you pay an extra premium" are different promises. M6 asks for a model that reads this, of another
family than the models that answer, checked against people's marks (docs/spec.md).

How others do it, read on 2026-12-29:

- **Good or bad, with a reason, checked against people.** [Chrome's guide](https://developer.chrome.com/docs/ai/evals/expert-judge)
  starts with 30 to 50 answers that an expert marked, asks for a kappa of at least 0.61, and then uses 15 to 20 new
  answers as a last check. Kappa is agreement above what two people who guess would reach: 0 is chance, 1 is full.
- **Another family.** Judges of four families gave answers of their own family 3.4 to 8.4 percentage points more
  ([arXiv 2609.17857](https://arxiv.org/abs/2609.17857)).
- **Style moves the mark.** In 375 pairs it moved it by 0.10 to 0.76, depending on the judge
  ([arXiv 2604.23178](https://arxiv.org/html/2604.23178)).

## Decision

1. **Gemma 4 12B** (`gemma4:12b-it-q4_K_M`) in Ollama with thinking, temperature 0, at most 6000 tokens. It is the only
   one of four candidates that met the rule committed before any of them read an answer.
2. **One answer at a time,** with its quotes and their headings, good or bad, the reason before the mark. The rubric is
   in `evaluation/judge.py`.
3. **No mark counts as bad:** nobody has said that the answer is good.
4. **The exam decides.** 30 other labelled answers, read once (`make judge EXAM=1`): kappa at least 0.61 and
   at most 1 bad answer called good. A judge that fails is not used, and another one needs new answers for its exam.

## Evidence

`make judge`, 2026-12-30. Fewer mistakes is better, a higher kappa is better:

| Candidate | kappa | Bad called good | Good called bad | Marks changed by politeness | Changed numbers called good | No mark, of 50 | Seconds a mark |
|---|---|---|---|---|---|---|---|
| Qwen 3.5 9B | 0.59 | 3 of 7 | 0 of 8 | 1 of 15 | 0 of 20 | 0 | 6 |
| Gemma 4 12B | 0.59 | 2 of 7 | 1 of 8 | 2 of 15 | 1 of 20 | 0 | 6 |
| Qwen 3.5 9B, thinking | 0.73 | 2 of 7 | 0 of 8 | 2 of 15 | 0 of 20 | 17 | 264 |
| **Gemma 4 12B, thinking** | 0.73 | 1 of 7 | 1 of 8 | 1 of 15 | 0 of 20 | 1 | 26 |

The judge read the 15 answers once more (`experiments/judge_again.py`): 0 of 15 marks differ, so one reading is enough by
the rule written before it. That still allows up to 22% (95% interval).

The missing mark is a07, a good answer, both times: the thinking used up all 6000 tokens before the first word. It is
the one good answer called bad. The limit stays, because another one would be another judge than the one measured.

**The exam,** `make judge EXAM=1`, read once on 2026-12-30:

| kappa with the labels | Bad called good | Good called bad | No mark, of 30 | Pass |
|---|---|---|---|---|
| 0.93 | 1 of 16 | 0 of 14 | 2, both bad answers | yes |

It passed by the rule. Its mistake (a27) starts in our cut of the terms: [`measurements.md`](../measurements.md).

**Found after the exam:** Bielik 7B wrote 14 of the 16 bad answers and Haiku 2, and the judge let 1 of those 2 through. No bad
answer is from Sonnet, which answers the customers. Before the judge says anything about Sonnet, it has to be tried on bad
answers of Sonnet. The owner moved this second exam to M9, on the rented GPU (2026-12-30; the rules are in
[`spec.md`](../spec.md), M6), so this record stays proposed until then.

## Consequences

- The labels are not independent of Claude: it marked 14 of the 15 and the owner approved them. Of the 30 the owner
  read 8, with the marks of ten Claude agents in sight, and took the mark of most agents for the other 22. The exam shows agreement with those labels.
- The 15 answers could not show that the judge is good; they only chose it. The exam can, within its size: 1 of 16 let
  through still allows up to 30% (95% interval).
- The candidates were found by licence, memory and family. Which models others use as judges, and how they do in Polish, was
  not researched first: the measurement chose the better of two, and a better third may exist.
- It is free and no text leaves the laptop, but it does not run in CI, so the gate keeps its marks by code (decision 0021).
- 26 seconds a mark (median) on a laptop, over 3 minutes when it thinks to the limit.
- The rubric is about the quote only. An answer that is true and beside the question is good for this judge;
  `make compare-answers` and the golden set look at that.

## Alternatives

- **The same models without thinking:** 6 seconds a mark, and both let too many bad answers through.
- **Claude as the judge:** it writes the answers of the service, so it would mark its own family.
- **A paid model of another family:** no candidate yet, because a free one met the rule. It would have been the next step after a
  failed exam.
- **[RAGAS](https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/), faithfulness:** a model
  splits the answer into claims and checks each against the passages. It needs a judge that people have checked too, and
  it reads all passages, while our customer sees only the quotes.
