# 0011 Embedding models run with sentence-transformers, tokens counted with tokenizers

## Status

Accepted (2026-12-26, both libraries reviewed with the owner).

## Context

M2 needs vectors from three models and a token count for the 450-token limit (decision 0010). Read on
2026-12-26: stars from the GitHub API, downloads of the last month from pypistats.org, releases from
PyPI, packages from `uv pip compile --only-binary :all: --python-version 3.14 --python-platform
x86_64-unknown-linux-gnu`.

| Library | GitHub stars | Downloads | Packages on Linux | Of them CUDA | Our three models |
|---|---|---|---|---|---|
| [sentence-transformers](https://github.com/huggingface/sentence-transformers) 6.3.0 (2026-11-11, Apache-2.0) | 19,427 | 22 M | 66 | 18 | all |
| [transformers](https://github.com/huggingface/transformers) 5.27.1 (2026-12-11, Apache-2.0) | 170,293 | 119 M | 33 | 0, without torch | all, with our own pooling code |
| [fastembed](https://github.com/qdrant/fastembed) 0.10.0 (2026-12-14, Apache-2.0) | 3,402 | 9 M | 29 | 0 | e5-large only |

| Tokenizer library | GitHub stars | Downloads | Packages on Linux |
|---|---|---|---|
| [tokenizers](https://github.com/huggingface/tokenizers) 1.0.1 (2026-12-24, Apache-2.0) | 11,451 | 251 M | 16, of which 7 new to our CI |
| [tiktoken](https://github.com/openai/tiktoken) 0.14.0 (2026-08-17, MIT) | 19,915 | 254 M | 7 |
| [sentencepiece](https://github.com/google/sentencepiece) 0.2.3 (2026-11-05, Apache-2.0) | 12,240 | 30 M | 1 |

- The tokenizers of e5-large and bge-m3 counted the same number of tokens in all 4,408 headings and
  paragraphs of the corpus.
- transformers 5.27.1 requires `tokenizers<0.24.0`, so the lock file has 0.23.3 instead of 1.0.1.

## Decision

sentence-transformers runs the models, the rerankers of M3 too (`CrossEncoder`). It is in its own
dependency group, `embeddings`, and is imported by name when a model is first needed, so CI does not
install it. Every model is pinned to a commit of its repository. `tokenizers` is a dependency of the package and counts with the tokenizer of
e5-large. Vectors are saved per model in SQLite under `data/cache/vectors/`.

## Alternatives

- transformers alone: the pooling differs per model (mean of the tokens for e5-large, first token for bge-m3, last for Qwen3), so we would write
  and test what sentence-transformers reads from each model's own configuration.
- fastembed: light and made for Qdrant, but it has one of our three models.
- tiktoken: counts tokens of OpenAI's models. sentencepiece: not tried, since `tokenizers` reads the
  tokenizer file each model publishes.
- Vectors in Qdrant: right for the service (M3 on), but a comparison would need nine collections and a
  running database to divide numbers.

## Consequences

`make compare` downloads several GB of model files on its first run and needs a GPU to be quick; a
repeated run reads the vectors from disk. CI checks the scoring and the vector store with a fake model, never the
real ones.
