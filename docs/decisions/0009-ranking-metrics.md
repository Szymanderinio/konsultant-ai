# 0009 Ranking metrics: our own, checked against trec_eval

## Status

Accepted (2026-12-25, reviewed with the owner).

## Context

M2 compares models and chunkers by recall@k, MRR and nDCG@k. A wrong metric would make every table in
the README wrong without failing anything. Read and measured on 2026-12-25:

- trec_eval is the ["evaluation software used in the Text Retrieval
  Conference"](https://github.com/usnistgov/trec_eval); `ir-measures` 0.4.3 (Apache-2.0) calls it
  from Python through `pytrec-eval-terrier`.
- On 1000 random rankings our functions and `ir-measures` gave the same R@5, RR@5 and nDCG@5; the
  largest difference was 0. With a deliberate bug in one function, that metric differed by 0.17-0.80.
- `uv pip compile --only-binary :all: --python-version 3.14`: `ir-measures` resolves to 4 packages,
  `ranx` 0.3.21 to 37.

## Decision

The metrics are our own functions in `konsultant_ai.evaluation.metrics`. `ir-measures` is a dev
dependency, and `make test` compares both on 300 random rankings.

## Alternatives

- Only the library: the package would need it at run time to divide two numbers, and its input format
  (scores instead of an order) hides what is counted.
- Only our functions with hand-computed cases: a shared misunderstanding of the definition would pass.
- `ranx`: the same measures, but pandas, numba and matplotlib come with it.

## Consequences

A change to a metric fails `make ci` unless trec_eval agrees with it. A metric trec_eval does not have
would need another reference: revisit then.
