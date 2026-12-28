# 0016 Token weights of bge-m3: its own layer on top of sentence-transformers

## Status

Superseded by [0017](0017-search-for-the-service.md) (2026-12-28): after the reranker the weights are a tie with
BM25, so the code is removed. It is in commit `32801ee`. Accepted earlier the same day by the owner.

## Context

bge-m3 can give each token of a text a weight, next to the vector of the whole text. The search then adds
up the products of the weights that a question and a chunk share (sparse vectors). It is BM25 with weights
that the model chose, and it is one of the variants M3 compares (docs/spec.md). sentence-transformers,
which runs our models (decision 0011), does not read the layer that computes these weights.

Read on 2026-12-28 (pypistats.org, PyPI, GitHub API; packages from `uv pip compile --only-binary :all:
--python-version 3.14 --python-platform x86_64-unknown-linux-gnu`):

| Library | Stars | Downloads a month | Packages on Linux | Token weights of bge-m3 |
|---|---|---|---|---|
| [sentence-transformers](https://github.com/huggingface/sentence-transformers) 6.3.0 (Apache-2.0) | 19,437 | 21.9 M | 66, already ours | the state of every token, without the last layer |
| [FlagEmbedding](https://github.com/FlagOpen/FlagEmbedding) 1.4.2 (MIT), by the authors of the model | 12,448 | 0.5 M | 87 | yes |
| [fastembed](https://github.com/qdrant/fastembed) 0.10.0 (Apache-2.0) | 3,402 | 9.0 M | 29 | no ([issue 107](https://github.com/qdrant/fastembed/issues/107) open) |
| [text-embeddings-inference](https://github.com/huggingface/text-embeddings-inference), a server | 5,185 | | | no ([pull request 899](https://github.com/huggingface/text-embeddings-inference/pull/899) open) |

The rule was written down before the run: our layer is enough if no weight differs from FlagEmbedding by
0.01 or more and both find the answers of the same questions in the first 5 and the first 20. Otherwise
FlagEmbedding. Result on 634 chunks and 137 questions, throwaway scripts, float16 on an M3 Pro: 65,920
weights, the largest difference 0.0001, the same questions in the first 5 and the first 20.

What the weights find, before a reranker, on the 122 answerable questions (RRF with k=2 for the pairs):

| Search | In the first 5 | In the first 20 |
|---|---|---|
| by meaning | 96 | 111 |
| by meaning + BM25 on lemmas | 89 | 111 |
| by meaning + token weights | 86 | 111 |
| BM25 on lemmas alone | 52 | 80 |
| token weights alone | 53 | 79 |

## Decision

`encoder_with_token_weights` in `retrieval/models.py`: sentence-transformers runs bge-m3 once and returns
the vector of the text and the state of every token; the layer the authors publish beside the model
(`sparse_linear.pt`, pinned to the same commit) turns each state into a weight. Qdrant keeps the weights
as a sparse vector.

## Alternatives

- FlagEmbedding: the same weights with 21 more packages, and a second library that loads the same model.
- fastembed, text-embeddings-inference: do not have these weights yet.
- No token weights: before a reranker they are a tie with BM25 (5 questions found only with the weights, 8
  only with BM25, p = 0.58). After a reranker they are not measured on this set, so they stay in the table.

## Consequences

- One pass of the model gives both vectors of a question.
- Unlike BM25 this needs no Polish word forms: the model cuts "kluczyk" into "klucz" and "yk".
- `torch` reads the layer from a pickle, so it is loaded with `weights_only=True`.
- CI checks the formula on a case worked out by hand. The comparison with FlagEmbedding is not a test: it
  needs the real model and a library we do not install. Repeat it when bge-m3 gets another revision.
- If `make compare-search` shows no gain after the reranker, this code goes away.
