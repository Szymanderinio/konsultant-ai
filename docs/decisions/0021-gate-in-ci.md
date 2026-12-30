# 0021 A gate of 20 questions, marked by code, run in CI by a label

## Status

Accepted (2026-12-30): the owner chose the limit of 19 and one run, after reading what 18 and three runs would change.

## Context

A changed prompt or model can answer worse without any unit test failing. M6 asks for a gate in CI on 10 to 20 examples,
run by a label, and for large runs through the Batch API (docs/spec.md). Open: what is asked, who marks, where the limit
is, and what a red gate means when the same prompt never answers twice in the same words.

How others do it, read on 2026-12-30:

- **The limit is measured, not picked.** [OpenRouter's guide](https://openrouter.ai/blog/tutorials/how-to-gate-pull-requests-on-llm-evals-in-ci/)
  runs the unchanged branch six times: "That lowest pass rate is your floor, and you set your threshold at or below it."
- **Size.** [Langfuse](https://langfuse.com/resources/engineering/llm-regression-testing): "tens to low hundreds of items is
  the practical range for a PR gate. Below roughly 20 items, one flaky output moves an average score by 5 percentage
  points or more".
- **What blocks.** The same page: block on deterministic metrics and on a judge "that has been stable across enough
  runs to trust"; a judge that is still being calibrated only warns.
- **A floor is not enough.** An article on the [Stack Overflow blog](https://stackoverflow.blog/2026/10/07/evals-as-a-deployment-gate-and-how-to-know-when-they-drift/)
  compares every run with the last good release too, because a slow decline stays above the floor.

## Decision

1. **Questions.** 20 of the golden set, drawn with a fixed seed: 14 whose passages hold the answer, 2 where the search
   missed it, 4 that the terms do not answer. The passages are fixed by their hash, so a red gate points at the prompt,
   the model or the check of the reply, never at the search. A changed chunk stops the gate until a new draw.
2. **Marks by code.** A reply is good when it is good for `make compare-answers` and every number in it is in its quotes
   or in the question. The judge is not in the gate: it has not been tried on mistakes of Sonnet and needs a laptop with Ollama.
3. **Limit: 19 of 20,** the lowest of 10 runs of the prompt as it is.
4. **By the label `gate`** on a pull request, because a run costs about 0.25 USD. A fork gets no key, so the job is
   skipped there.
5. **Large runs in a batch** (`make compare-answers BATCH=1`) with the Anthropic SDK: LiteLLM has no batches for Claude.
   A test compares the request with the one LiteLLM sends. A missing reply is an error, not a smaller result.

## Evidence

Good replies of 20 in each run, `experiments/gate_breaks.py`, 2026-12-30:

| Version | Runs | Refused |
|---|---|---|
| As it is, the runs that set the limit | 20, 20 and eight times 19 | |
| As it is, 10 new runs | 18 and nine times 19 | 1 of 10 |
| Without rule 3 (say nothing when the passages do not answer) | 17, 17, 17 | 3 of 3 |
| Prompt cut to one sentence | 12, 10, 14 | 3 of 3 |
| Sentences numbered one too high | 8, 7, 8 | 3 of 3 |
| Haiku instead of Sonnet | 18, 18, 16 | 3 of 3 |

The rules about the runs were committed before them (docs/spec.md, M6).

On GitHub, pull request 8: 6 minutes, of which 5.5 convert the documents and 27 seconds are the gate. The insurers' pages
let the runner in, and every passage cut on Linux had the same hash as on the Mac. The documents are then in the cache.

A batch of the 137 questions: 133 good for 0.84 USD, live 133 for 1.69 USD, the same mark on every question
(`experiments/batch_and_live.py`).

## Consequences

- About one run in ten is red without a fault; 10 runs cannot tell 1 in 10 from 1 in 3 (at most 39%, with 95%
  confidence). The gate prints the replies that were not good. One reply short: run it once more before the prompt is
  blamed.
- One question (q036) fails almost every time although its reply is right: it counts the days that are left, and that
  number is in no quote. In practice the gate has room for no other mistake.
- The gate sees large breaks. A prompt that is worse on 3 questions of 137 can get through; `make compare-answers` before
  a release is for that.
- All 20 questions are in Polish.
- It asks the model that the service answers with (`ANSWERS_WITH`), so a new one meets the gate. The agent's own prompt and
  steps are not in it: `make compare-agent` is for them.
- With the label on, every push asks again and costs again: put the label on when the prompt is ready, and take it off.

## Alternatives

- **The judge in the gate.** Others do it once the judge is trusted; ours would need a paid model or a GPU in CI.
- **A limit of 18.** No false alarm in 20 runs, but Haiku passes in 2 runs of 3.
- **Three runs and the majority,** as OpenRouter advises: fewer false alarms for three times the price. Worth it when
  false alarms become a nuisance.
- **langfuse/experiment-action:** posts the scores on the pull request, but keeps the questions in a dataset at
  Langfuse; ours are in the repository, where a change of them is reviewed.
- **On every pull request:** most of them change neither the prompt nor the model.
