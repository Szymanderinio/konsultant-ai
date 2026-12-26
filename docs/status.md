# Status

One row per milestone of [`spec.md`](spec.md). A milestone is done when every acceptance criterion
passes; the row then names the commit.

| Milestone | State | Evidence |
|---|---|---|
| M0 Foundation | done | `make ci` and `make test-integration` green, 2026-12-21, `9fe5330`; first audit in [`audits/2026-12-21.md`](audits/2026-12-21.md) |
| M1 Corpus and golden set | done | `make corpus`, `make test`, `pytest -m corpus` green, 2026-12-22, `58b6506`; decisions 0007–0008 accepted |
| M2 Chunking and embeddings | done | `make ci`, `pytest -m corpus` and `make compare` green, 2026-12-26, `7b6e1cd`; table in the README; decisions 0009–0011 accepted |
| M3 Hybrid search and reranking | not started | |
| M4 Answering service | not started | |
| M5 Agent | not started | |
| M6 Evaluation | not started | |
| M7 Guardrails | not started | |
| M8 Experiments | not started | |
| M9 GPU session | not started | |
| M10 Demo | not started | |

## Open items

- GitHub repository: private until publication (plan: day 4); first CI run green on 2026-12-21
  (run 50823608370, jobs `checks` and `integration`).
