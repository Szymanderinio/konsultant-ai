# Status

One row per milestone of [`spec.md`](spec.md). A milestone is done when every acceptance criterion
passes; the row then names the commit.

| Milestone | State | Evidence |
|---|---|---|
| M0 Foundation | done | `make ci` and `make test-integration` green, 2026-12-21, `9fe5330`; first audit in [`audits/2026-12-21.md`](audits/2026-12-21.md) |
| M1 Corpus and golden set | done | `make corpus`, `make test`, `pytest -m corpus` green, 2026-12-22, `58b6506`; decisions 0007–0008 accepted; audited with M2 in [`audits/2026-12-26.md`](audits/2026-12-26.md) |
| M2 Chunking and embeddings | done | `make ci`, `pytest -m corpus` and `make compare` green, 2026-12-26, pull request 1; table in the README; decisions 0009–0011 accepted; audit in [`audits/2026-12-26.md`](audits/2026-12-26.md) |
| M3 Hybrid search and reranking | in progress | Tables in the chunks (decision 0012), the words for BM25 (decision 0013), chapter titles and variants of the chunks (decision 0010), the index in Qdrant with hybrid search (decisions 0014 and 0016), the reranker (decision 0015), `make compare-search` ready to run (decision 0017): `make ci`, `make compare`, `make test-corpus` and `make test-integration` green, 2026-12-28; branch `feat/m3-hybrid-reranking` |
| M4 Answering service | not started | |
| M5 Agent | not started | |
| M6 Evaluation | not started | |
| M7 Guardrails | not started | |
| M8 Experiments | not started | |
| M9 GPU session | not started | |
| M10 Demo | not started | |

## Open items

- The repository is private until M3 is done (the owner's decision, 2026-12-26). Before that the README
  gets its final order: results first, one real question with the passage that answers it, then how
  the project is built, with the two images there.
- No question names a paragraph or a point ("§ 12 ust. 3"). Customers hardly ever do: 2 of 14,698
  questions in [InsuranceQA](https://huggingface.co/datasets/rvpierre/insurance-qa-en), read on
  2026-12-27. The number of a list item is still not in its chunk (decision 0010); M4 needs it to cite
  a point.
- The owner has not yet read the questions added in M3: six about tables (q091–q096) and 41 about variants
  (q097–q137).
- 9 of the 56 Generali chunks about one of its four insurances do not say which one (decision 0010).
- Embeddings alone, hybrid search and hybrid search with a reranker are a tie in the first 5 since the
  chunks have chapter titles (decision 0014, a throwaway script). `make compare-search` has not run yet;
  decision 0017 says how its table picks the search for M4.
- No person has read the 137 questions against the documents (`eval/README.md`). The owner
  reads a sample of about 10 before publication (agreed 2026-12-26); M6 needs 30 human labels in any case.
