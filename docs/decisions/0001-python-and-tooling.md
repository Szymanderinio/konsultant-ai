# 0001 Python 3.14, uv, src layout

## Status

Accepted (2026-12-21, reviewed with the owner).

## Context

The project pulls compiled ML dependencies from M1 on (Docling, torch, spaCy, numpy) and serves
Bielik with vLLM on a rented GPU in M9. The newest CPython on the development Mac is 3.14.4
(`uv python list --only-installed`, 2026-12-21).

Measured on 2026-12-21, wheels only (`uv pip compile --only-binary :all:`):

- the whole planned stack for macOS arm64 (fastapi, uvicorn[standard], httpx, psycopg[binary], redis,
  pydantic-settings, qdrant-client, docling, sentence-transformers, FlagEmbedding, rank-bm25, spacy,
  presidio-analyzer, presidio-anonymizer, langgraph, litellm, langfuse, anthropic, mlx-whisper,
  aiokafka) resolves on 3.13 and on 3.14 to the same 212 packages. It needs
  `MACOSX_DEPLOYMENT_TARGET=14.0`: `docling-parse` 7.29.1 ships `macosx_14_0_arm64` wheels only;
- vLLM 0.35.0 resolves on 3.13 and 3.14 for `x86_64-manylinux_2_28`;
- `pl_core_news_lg` 3.8.0 is a `py3-none-any` wheel;
- this repo's tests pass on 3.14.4: `uv run --python 3.14 pytest -m "integration or not integration"`,
  283 passed;
- 3.15 is out: vLLM 0.35.0 and presidio-analyzer 2.2.366 require Python below 3.15.

## Decision

Python 3.14 (`.python-version`, `requires-python = ">=3.14"`, ruff `py314`, basedpyright `3.14`),
managed with uv; the package lives in `src/konsultant_ai` (an import of the package always means the
installed one, never a stray folder).

## Alternatives

- 3.13: resolves the same stack; nothing it offers that 3.14 does not, and it leaves support earlier.
- 3.15: blocked by vLLM and Presidio (see Context).

## Consequences

A dependency added later is checked the same way (`uv pip compile --only-binary :all:` for 3.14)
before it is used. A wheel resolution says a package installs, not that it behaves the same on 3.14:
each milestone's tests are the runtime check.
