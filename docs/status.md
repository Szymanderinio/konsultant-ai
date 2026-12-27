# Status

One row per milestone of [`spec.md`](spec.md). A milestone is done when every acceptance criterion
passes; the row then names the commit.

| Milestone | State | Evidence |
|---|---|---|
| M0 Foundation | done | `make ci` and `make test-integration` green, 2026-12-21, `9fe5330`; first audit in [`audits/2026-12-21.md`](audits/2026-12-21.md) |
| M1 Corpus and golden set | done | `make corpus`, `make test`, `pytest -m corpus` green, 2026-12-22, `58b6506`; decisions 0007–0008 accepted; audited with M2 in [`audits/2026-12-26.md`](audits/2026-12-26.md) |
| M2 Chunking and embeddings | done | `make ci`, `pytest -m corpus` and `make compare` green, 2026-12-26, pull request 1; table in the README; decisions 0009–0011 accepted; audit in [`audits/2026-12-26.md`](audits/2026-12-26.md) |
| M3 Hybrid search and reranking | in progress | Tables in the chunks (decision 0012) and the words for BM25 (decision 0013): chapter titles in the chunks (decision 0010): `make ci`, `make compare` and `make test-corpus` green, 2026-12-28; branch `feat/m3-hybrid-reranking` |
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
- The owner has not yet read the six questions about tables (q091–q096).
- 33 of the 39 chunks of UNIQA § 3 do not name their variant, and 84 of 191 PZU chunks name none of its
  insurances. The name in the searched text costs two questions (decision 0010); the proposal is to keep
  it next to the text, for the model that answers. The owner decides.
- No person has read the 96 questions against the documents (`eval/README.md`). The owner
  reads a sample of about 10 before publication (agreed 2026-12-26); M6 needs 30 human labels in any case.
