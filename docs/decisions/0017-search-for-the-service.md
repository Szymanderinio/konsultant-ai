# 0017 Which search the service uses

## Status

Accepted (2026-12-28): the rule, before the run of `make compare-search`. The result is below the rule, and what
was measured after it is in "Checked afterwards".

## Context

M4 needs one search. `make compare-search` measures five searches, each without a reranker and with two, on
the 122 answerable questions (docs/spec.md, M3). With six comparisons one of them can look good by chance, so
what counts is decided first. The comparisons are the `STEPS` in `evaluation/compare_search.py`.

Known before the run, from throwaway scripts:

- Without a reranker the second list does not help: by meaning 96 in the first 5, with BM25 89, with the
  token weights 86 (decision 0016).
- On 320 questions that name a paragraph ("Co mówi § 13 OWU PZU Auto?") BM25 beside the meaning finds 258 in
  the first 5 and the meaning alone 69. After bge-reranker-v2-m3, on every tenth of them: 31 and 20 of 32
  (2026-12-27, chunks before the chapter titles).
- The golden set has no such question, and customers hardly ever ask one (docs/status.md, open items).

Read on 2026-12-28, each on its own data and with its own measure:

- [Microsoft](https://techcommunity.microsoft.com/blog/azure-ai-foundry-blog/azure-ai-search-outperforming-vector-search-with-hybrid-retrieval-and-reranking/3929167),
  customer data, NDCG@3 from 0 to 100, more is better: vectors 43.8, hybrid 48.4, hybrid and a reranker 60.1.
  On queries of a few keywords: 11.7, 61.0 and 66.9.
- [Anthropic](https://www.anthropic.com/engineering/contextual-retrieval), answers missing from the first 20,
  less is better: embeddings 5.7%; embeddings of chunks with a sentence of context 3.7%, with BM25 2.9%, and a
  reranker 1.9%.
- [PIRB](https://arxiv.org/abs/2402.13350), 41 Polish tasks, NDCG@10, more is better: e5-large 57.4, with BM25
  58.5. The gain is mainly on names and special terms.

The shortest question of the golden set has 7 words, so queries of a few keywords are not in it either.

## Decision

What decides is the number of answers in the first 5, since the answering model reads five chunks. "Better"
means more questions gained than lost, with p < 0.05 in the exact sign test.

1. bge-reranker-v2-m3 goes in if it is better than no reranker.
2. BM25 on dictionary forms, joined with RRF, goes in unless the meaning alone is better, both with the
   reranker. A tie is enough here, because of the paragraph questions above.
3. Words as written, DBSF, the token weights or Qwen3-Reranker replace the choice only if they are better.
   Otherwise the code of the token weights is removed.
4. The time does not decide: this machine is not the one the service will run on. The table shows it, and M9
   measures the reranker on a GPU.
5. After this run about 30 queries of a few keywords are written and measured, and reported apart. They do not
   change the choice by themselves: if they disagree with it, the owner decides with both numbers.

If the reranker does not pass the first point, the other steps say nothing about the service, and a new
comparison is written down first.

### Result (2026-12-28, code of commit `2f12d7c`)

Answers in the first 5 of 122, more is better; [`measurements.md`](../measurements.md) has the whole table.

| Search | no reranker | bge-reranker-v2-m3 | Qwen3-Reranker-0.6B |
|---|---|---|---|
| by meaning | 96 | 106 | 103 |
| + BM25, words as written | 83 | 106 | 105 |
| + BM25, dictionary forms | 87 | **107** | 105 |
| + BM25, dictionary forms, DBSF | 80 | 107 | 106 |
| + token weights | 86 | 108 | 104 |

1. The reranker goes in: 13 questions gained, 3 lost, p = 0.021.
2. BM25 on dictionary forms with RRF goes in on a tie: 2 gained, 1 lost.
3. Nothing replaces them: words as written, DBSF and the token weights are ties, Qwen3 gained 1 and lost 4.
   The code of the token weights is removed, and their rows are left out of the table.
4. The 30 short queries agree. In the first 5 of 30: by meaning 21, and 23 with the reranker; with BM25 22,
   and 24 with the reranker. The gain that Microsoft saw on such queries is not visible here.

What this does not prove:

- With six comparisons at p < 0.05 one could pass by chance, and 0.021 would not pass a limit divided by six
  (0.008). The same reranker on the chosen hybrid search, not one of the six, gained 23 and lost 3.
- The 122 questions are the ones the variants were compared on, so 107 is not a promise for new questions.

The throwaway script gave the hybrid 89, this run 87. In q063 and q122 two chunks tie for the fifth place, and
Qdrant puts the other one first.

### The same comparison after the repair of the titles (2026-12-28)

The audit found false titles in 31 chunks (decision 0010), so the whole table was measured again on the repaired
chunks, without the token weights, whose code is gone. The same rule gives the same choice.

| Search | no reranker | bge-reranker-v2-m3 | Qwen3-Reranker-0.6B |
|---|---|---|---|
| by meaning | 96 | 107 | 103 |
| + BM25, words as written | 82 | 106 | 104 |
| + BM25, dictionary forms | 88 | **108** | 105 |
| + BM25, dictionary forms, DBSF | 81 | 108 | 105 |

The reranker: 13 questions gained, 2 lost, p = 0.007. BM25: 2 gained, 1 lost, a tie. Nothing replaces them: words
as written 1 gained, 3 lost; DBSF 2 and 2; Qwen3 0 and 4.

### Checked afterwards (2026-12-28)

The chosen search on the repaired titles, `experiments/search_settings.py`, more is better.

- **The reason for BM25** is measured on all paragraphs, below.
- **20 chunks for the reranker stay.** Rule: 30 or 50 replace 20 only if better with p < 0.05. It was written before
  the first run, in the owner's notes; in this repository it came in together with the result.

  | Chunks the reranker reads | 5 | 10 | 15 | 20 | 30 | 50 |
  |---|---|---|---|---|---|---|
  | answers in the first 5, of 122 | 88 | 102 | 105 | **108** | 109 | 109 |
  | the right chunk is among them, of 122 | 88 | 105 | 108 | 111 | 115 | 120 |

  With 50 the reranker sees 9 more right chunks, and one more reaches the first 5 (2 gained, 1 lost, p = 1). With 10 it
  loses 7 and gains 1 (p = 0.07).
- **How large systems do it,** pages read that day: the same two steps, and more chunks for the reranker.
  [Azure AI Search](https://learn.microsoft.com/en-us/azure/search/semantic-search-overview) gives it the first 50,
  [Anthropic](https://www.anthropic.com/engineering/contextual-retrieval) 150 and keeps 20,
  [Vespa](https://docs.vespa.ai/en/ranking/cross-encoders.html) 25 in its examples.
- **The two seconds are of the laptop.** Vespa recommends a GPU for models over 30–40 million parameters; ours has
  568 million. [A published benchmark](https://arxiv.org/html/2612.08384) (table 9) gives this model 208 pairs a second
  on an RTX 3090, so 20 chunks would take about 0.1 s. That is arithmetic on somebody else's measurement: M9 measures
  20 and 50 chunks on our GPU, the time and whether the answers stay the same.

### All paragraphs instead of a sample (2026-12-28)

The reason for BM25 rests on 32 questions, every tenth paragraph. A second script took another tenth, 19 of them the
same, and found 24 with BM25 and 10 without, against 26 and 14: the number depends on the sample. So no
sample: every paragraph whose number appears once in its document is asked, 319 in five documents, with
`experiments/search_settings.py paragraphs`.

Rule, committed before the run (`f7d41eb`): BM25 stays if it gains more answers than it loses with p < 0.05. If not, the reason for
point 2 is gone and the service searches by meaning only.

Answers in the first 5 of 319, both with the reranker, more is better: by meaning 104, with BM25 **232** (128 gained,
0 lost, p < 0.001). BM25 stays. The questions are made from a template ("Co mówi § 13 OWU autocasco?") and customers
rarely ask like that, so this says what BM25 adds on such questions, not how often it helps.

### Equal points (2026-12-28)

RRF gives points for places, so many chunks have the same number of points, and Qdrant puts those in another order
each time. The audit of M4 saw it when a rebuilt index gave other passages for 5 of 137 questions. Each question asked
twice, `experiments/equal_points.py`, less is better:

| The 20 chunks for the reranker | another order | other chunks |
|---|---|---|
| RRF of Qdrant, the same index | 88 of 137 | 13 of 137 |
| RRF of Qdrant, the index built again | 93 of 137 | 10 of 137 |
| our RRF, both | 0 | 0 |

- **How large systems do it.** Lucene, under Elasticsearch, breaks the ties of
  [its RRF](https://github.com/apache/lucene/blob/main/lucene/core/src/java/org/apache/lucene/search/TopDocs.java) by
  the id of the document. [Elastic](https://www.elastic.co/guide/en/elasticsearch/reference/8.17/consistent-scoring.html)
  on the same request in another order the second time: "this is a pretty bad experience".
- **Decided:** `search` asks Qdrant for both lists in one request and adds the points itself; the lower id wins. That
  rule comes from Lucene and was not chosen by its results. Asking Qdrant for more and sorting here is not enough: the
  order inside the list of BM25 changes too, before the points are given.
- **Rule for the numbers, committed before the run:** `make compare-search` and `experiments/search_settings.py` are
  run again, and the five points of this decision are applied to the new table. If they choose another search than
  before, the owner decides.
- **Result of `make compare-search`, 2026-12-28:** the answers in the first 5 and in the first 20 are the same in all
  12 rows as before, so the choice stays. So are the counts of `experiments/search_settings.py`: chunks for the
  reranker, paragraphs, and the overlap of decision 0010.

## Alternatives

- BM25 only when it is better on the 122 questions: simpler search, and questions about a paragraph get worse
  answers than we know how to give.
- The highest number in the table wins: with 15 rows the best one is partly luck.
- MRR instead of the first 5: says how high the answer is, which matters less to a model that reads all five.

## Consequences

The choice can be read from the table by anyone. A tie keeps the simpler part, except for BM25, where the reason
is written above.
