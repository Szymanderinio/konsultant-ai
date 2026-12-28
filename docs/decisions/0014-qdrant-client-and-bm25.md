# 0014 Qdrant through qdrant-client, BM25 from its text index

## Status

Accepted (2026-12-28, reviewed with the owner, who asked whether our own BM25 formula was needed).

## Context

Hybrid search joins two lists: chunks close in meaning (embeddings) and chunks that share words with the
question (BM25). M3 needs a client for Qdrant and something that computes BM25.

Clients, read on 2026-12-28 (pypistats.org, PyPI, GitHub API):

| Library | Downloads a month | GitHub stars | What it brings |
|---|---|---|---|
| [qdrant-client](https://github.com/qdrant/qdrant-client) 1.21.0 (2026-12-21, Apache-2.0) | 17.9 M | 1,390 | grpcio, protobuf, portalocker, HTTP/2 for httpx |
| langchain-qdrant | 1.2 M | not read | qdrant-client and LangChain |
| our own requests with httpx | | | nothing new, but every request and answer typed by hand |

Who computes BM25, measured on the 81 questions with the same spaCy words (decision 0013), chunks cut by
heading with the chapter title, answers in the first 5 (a throwaway script on Qdrant 1.20.2):

| BM25 from | BM25 alone | with bge-m3, RRF k=2 |
|---|---|---|
| our own formula, weights sent as a sparse vector | 35 | 59–60 |
| [fastembed](https://github.com/qdrant/fastembed) 0.10.0 (9.1 M downloads, 3,402 stars) | 35 | 59–60 |
| `qdrant/bm25`, computed in the server | 35 | 60 |
| a [text index with scoring](https://qdrant.tech/documentation/search/text-search/full-text-search/), new in Qdrant 1.20.0 | 35 | 59 |
| the same index on the unchanged text | 25 | 55 |

One question more or less comes from ties: Qdrant returns chunks with equal points in any order.

## Decision

`qdrant-client`, its async class. BM25 is the text index of Qdrant on a payload field that holds the
words from spaCy, split at spaces. Qdrant counts the words, their rarity and the length of the chunks.

## Alternatives

- Our own formula, fastembed: the same result with more code, or with onnxruntime. Both need the average
  length of a chunk from us; so does `qdrant/bm25`, and Qdrant's page on it recommends the text index.
- fastembed and Qdrant have no Polish word forms, so spaCy stays in every row.
- `rank-bm25` (10.8 M downloads, last release 2022) and `bm25s` (1.8 M) search in the memory of the
  process, beside Qdrant: a second index to keep in step.

## Consequences

- Qdrant below 1.20.0 cannot run this search. The image is pinned in `compose.yaml`.
- On these questions hybrid search alone finds fewer answers than the embeddings (66). After
  bge-reranker-v2-m3 on the first 20 the two are a tie: 66 and 65, MRR 0.69 and 0.64. The M3 table decides
  what the service uses, with the time of each.
- The questions rarely hold an exact name or number, where BM25 should help most. This set does not
  show that.
