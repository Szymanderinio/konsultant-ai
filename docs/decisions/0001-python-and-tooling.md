# 0001 Python 3.13, uv, src layout

## Status

Proposed (2026-12-21).

## Context

The project will pull compiled ML dependencies from M1 on (Docling, torch, spaCy, numpy). The newest
CPython on the development Mac is 3.14.4 (`uv python list --only-installed`, 2026-12-21); 3.13 is the
release before it.

Checked on 2026-12-21:

- `uv pip compile` for docling, torch, sentence-transformers, spacy, presidio-analyzer, qdrant-client,
  langgraph, litellm, langfuse and fastapi resolves on both 3.13 and 3.14 for macOS arm64
  (docling 2.159.1, torch 2.11.0, spacy 3.8.21, numpy 2.4.6).
- PyPI lists macOS arm64 wheels for both `cp313` and `cp314` for torch 2.11.0, spacy 3.8.21, blis 1.3.4,
  thinc 10.0.0 and numpy 2.4.6.

So 3.14 is not blocked today. The dependencies that are not checked yet are the later, smaller ones
(mlx-whisper, aiokafka, Presidio's spaCy models, a Bielik serving stack).

## Decision

Python 3.13 (`.python-version`, `requires-python = ">=3.13"`), managed with uv; the package lives in
`src/konsultant_ai` (an import of the package always means the installed one, never a stray folder).

## Alternatives

- 3.14: works for everything checked. Not chosen because the later dependencies are unchecked and a
  move to 3.14 costs one line once they are; a judgement, not a measurement.
- 3.12: works too (`TaskGroup` and `asyncio.timeout` exist since 3.11); older, with nothing to gain.

## Consequences

Moving to 3.14 is a one-line change plus `uv lock`; revisit when a milestone needs a 3.14-only feature
or once M8's dependencies are known.
