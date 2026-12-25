# 0009 Ranking metrics: our own, checked against scikit-learn

## Status

Accepted (2026-12-25, reviewed with the owner).

## Context

M2 compares models and chunkers by recall@k, MRR and nDCG@k. A wrong metric would make every table in
the README wrong without failing anything. Read and measured on 2026-12-25 (stars from the GitHub API,
downloads of the last month from pypistats.org, packages from `uv pip compile --only-binary :all:
--python-version 3.14 --python-platform x86_64-unknown-linux-gnu`):

| Library | GitHub stars | Downloads | Packages on Linux | Of them CUDA |
|---|---|---|---|---|
| [scikit-learn](https://github.com/scikit-learn/scikit-learn) 1.10.0 (2026-12-09, BSD-3) | 68,706 | 240 M | 7 | 0 |
| [sentence-transformers](https://github.com/huggingface/sentence-transformers) 6.3.0 (Apache-2.0) | 19,427 | 22 M | 66 | 18 |
| [torchmetrics](https://github.com/Lightning-AI/torchmetrics) 1.9.0 (Apache-2.0) | 2,495 | 13.5 M | 33 | 18 |
| [ir-measures](https://github.com/terrierteam/ir_measures) 0.4.3 (Apache-2.0) | 106 | 0.15 M | 4 | 0 |

- On 300 random rankings our functions and scikit-learn gave the same recall@5, 1 / place and nDCG@5;
  the largest difference was 2e-16. With a deliberate bug in one function, that metric differed by
  0.18-1.0.
- scikit-learn has no MRR. `label_ranking_average_precision_score` equals 1 / place when one chunk is
  good, and is another metric when several are.

## Decision

The metrics are our own functions in `konsultant_ai.evaluation.metrics`. scikit-learn is a dev
dependency, and `make test` compares both on 300 random rankings.

## Alternatives

- Only the library: the package would need it at run time to divide two numbers, its input format
  (scores instead of an order) hides what is counted, and MRR is missing.
- Only our functions with hand-computed cases: a shared misunderstanding of the definition would pass.
- `ir-measures`, a wrapper of trec_eval: all three metrics, but hardly used in production.
- `torchmetrics`, or the evaluator of `sentence-transformers`: all three metrics, but CUDA packages in
  every CI run; the evaluator's nDCG knows only good or not good, without partial answers.

## Consequences

A change to recall@k, nDCG@k or the place in MRR fails `make ci` unless scikit-learn agrees with it.
The cut at k and several good chunks in MRR rest on the hand-computed cases alone.
