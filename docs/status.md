# Status

One row per milestone of [`spec.md`](spec.md). A milestone is done when every acceptance criterion
passes; the row then names the commit.

| Milestone | State | Evidence |
|---|---|---|
| M0 Foundation | done | `make ci` and `make test-integration` green, 2026-12-21, `9fe5330`; first audit in [`audits/2026-12-21.md`](audits/2026-12-21.md) |
| M1 Corpus and golden set | not started | |
| M2 Chunking and embeddings | not started | |
| M3 Hybrid search and reranking | not started | |
| M4 Answering service | not started | |
| M5 Agent | not started | |
| M6 Evaluation | not started | |
| M7 Guardrails | not started | |
| M8 Experiments | not started | |
| M9 GPU session | not started | |
| M10 Demo | not started | |

## Open items

- Decisions 0001–0006 are `Proposed`: the owner reviews them with the assistant after the asyncio
  topics (2026-12-21).
- GitHub repository: private until publication (plan: day 4); first CI run green on 2026-12-21
  (run 50823608370, jobs `checks` and `integration`).
