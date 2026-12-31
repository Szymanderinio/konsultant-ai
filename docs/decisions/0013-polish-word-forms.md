# 0013 Polish word forms for BM25: spaCy, its model downloaded apart

## Status

Accepted (2026-12-27, reviewed with the owner).

## Context

BM25 compares words letter by letter, and Polish changes their endings: "kluczyk", "kluczyka" and
"kluczyków" are three words. [BEIR-PL](https://arxiv.org/abs/2305.19840) names this as the reason BM25
is weak in Polish. Qdrant's own `qdrant/bm25` (1.20.2) takes `language: polish` without an error and
changes nothing: six forms stayed six words.

Search engines cut endings by rules (Stempel in Elasticsearch and Solr) or look up the dictionary form
(Morfologik in Solr); both are Java. What Python has, read on 2026-12-27 (GitHub API, pypistats.org, PyPI):

| Library | GitHub stars | Downloads a month | License |
|---|---|---|---|
| [spaCy](https://github.com/explosion/spaCy) 3.8.21 (2026-12-09) | 34,172 | 26 M | MIT, Polish models GPL-3.0 |
| [snowballstemmer](https://github.com/snowballstem/snowball) 3.2.1 (2026-12-02) | 903 | 35 M | BSD-3 |
| [simplemma](https://github.com/adbar/simplemma) 2.0.0 | 226 | 0.3 M | MIT |
| [morfeusz2](https://pypi.org/project/morfeusz2/) 1.99.16 | not on GitHub | 0.05 M | not checked |

Measured on the 75 questions of that day (BM25 and bge-m3 joined by RRF with k=2, first 20 to
bge-reranker-v2-m3; 50 candidates gave the same 60 with spaCy and took 4.1 s instead of 1.7 s, p95; a
throwaway script, to be repeated by the M3 one). Answers in the first 5:

| Word forms | before the reranker | after it |
|---|---|---|
| no BM25, embeddings alone | 56 | 58 |
| unchanged | 47 | 58 |
| Snowball | 53 | 59 |
| simplemma | 51 | 58 |
| morfeusz2 | 52 | 60 |
| spaCy, `lg` model (641 MB) | 53 | 60 |
| spaCy, `md` model (64 MB) | 54 | 59 |
| spaCy, `sm` model (27 MB) | 52 | 60 |

## Decision

spaCy with `pl_core_news_sm` 3.8.0. After the reranker all variants are within two questions, a tie, so
this decides: M7 needs spaCy anyway, to find names and places in personal data (it did not: 0025). "§ 13" and "art. 33" are
also one word each, because the number alone is in "13 dni" and "ust. 13". The text is lower-cased
first: spaCy leaves the "SZKODY" of a heading as it is and turns "szkody" into "szkoda" (the results are
a tie: 58 of 81 before the reranker either way).

The Polish models are GPL-3.0 and this project is MIT. The model is not in the repository nor in an
image: `make lemma-model` downloads it to `data/models/` (git-ignored) with its license file, and
refuses it when the SHA-256 differs. This is the careful choice, not legal advice.

## Alternatives

- Snowball: one package, a free license, the same result within a question. The first to try if spaCy
  is dropped from M7. Its Polish rules are from May 2026.
- The larger models: no better here. M7 tried the small one on names: 10 found, all wrong (decision 0025).
- simplemma, morfeusz2: rarely used.
- The model as a Python dependency: `uv.lock` and every image built from it would bring it in.

## Consequences

- spaCy is a model and errs on rare words: "kluczyka" stays as it is, "kluczyków" becomes "kluczyek".
- spaCy is in its own dependency group, `lemmas` (16 packages new to `uv.lock`), which CI does not install: unit tests use
  a fake, `make test-corpus` runs the real model. Since M7 Presidio installs the library everywhere (0025); the Polish
  model still comes only with `make test-corpus`.
- Cutting the 619 chunks of that day into words took 12 s, one question 5 ms (median) and 24 ms (p95).
- The Python process takes about 580 MB, and 2.1 GB at its peak when it reads all chunks in one call.
