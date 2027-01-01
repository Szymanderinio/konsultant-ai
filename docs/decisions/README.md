# Decisions

One record per choice that someone could reasonably make differently, from
[`0000-template.md`](0000-template.md). A record is `Proposed` until the project owner accepts it;
a later record can supersede an earlier one, which then says so. `make docs-check` fails when a record
misses one of the template's sections or this index. A milestone reaches `main` as one squashed commit; the
commits a record names are in its pull request on GitHub (`gh pr view <number> --json commits`).

| Record | Status |
|---|---|
| [0001 Python 3.14, uv, src layout](0001-python-and-tooling.md) | Accepted |
| [0002 Quality gates that block, not report](0002-quality-gates.md) | Accepted |
| [0003 Liveness and readiness, concurrent probes with a deadline each](0003-health-checks.md) | Accepted |
| [0004 Local services in one compose file](0004-local-services.md) | Accepted |
| [0005 Guardrails for AI coding agents](0005-agent-guardrails.md) | Accepted |
| [0006 Documentation an agent can use](0006-docs-for-agents.md) | Accepted |
| [0007 Corpus: six public documents, Docling without OCR, text per page](0007-corpus-conversion.md) | Accepted |
| [0008 Golden set: drafted by Claude Sonnet 5.6, reviewed by agents that did not draft it](0008-golden-set-drafting.md) | Accepted |
| [0009 Ranking metrics: our own, checked against scikit-learn](0009-ranking-metrics.md) | Accepted |
| [0010 Chunking: at most 450 tokens, an overlap of 90, cut from Docling's JSON](0010-chunking.md) | Accepted |
| [0011 Embedding models run with sentence-transformers, tokens counted with tokenizers](0011-running-embedding-models.md) | Accepted |
| [0012 Tables are in the chunks, one line per row with its column names](0012-tables-in-chunks.md) | Accepted |
| [0013 Polish word forms for BM25: spaCy, its model downloaded apart](0013-polish-word-forms.md) | Accepted |
| [0014 Qdrant through qdrant-client, BM25 from its text index](0014-qdrant-client-and-bm25.md) | Accepted |
| [0015 The reranker reads the variant in front of the text](0015-variant-for-the-reranker.md) | Accepted |
| [0016 Token weights of bge-m3: its own layer on top of sentence-transformers](0016-token-weights-from-bge-m3.md) | Superseded by 0017 |
| [0017 Which search the service uses](0017-search-for-the-service.md) | Accepted |
| [0018 The models run in one thread, and a new index replaces the old one behind an alias](0018-search-in-the-service.md) | Accepted |
| [0019 The model names its sentences first, and the answer streams once they are known](0019-answering.md) | Accepted |
| [0020 The model chooses the step, code guards the claim and the hand-off](0020-agent.md) | Accepted |
| [0021 A gate of 20 questions, marked by code, run in CI by a label](0021-gate-in-ci.md) | Accepted |
| [0022 The judge of the answers: Gemma 4 12B with thinking, on the laptop](0022-judge.md) | Proposed |
| [0023 When Claude fails, a consultant answers, not a weaker model](0023-no-weak-backup.md) | Accepted |
| [0024 A filter for attacks: an alarm first, chosen by a measurement](0024-attack-filter.md) | Accepted |
| [0025 Personal data is masked before anything reads a message, with Presidio](0025-masking.md) | Accepted |
| [0026 Harmful messages: what the assistant does, and the filter that notices them](0026-harmful-messages.md) | Accepted |
| [0027 Events: Kafka, and the mark "already done" in the same transaction as the effect](0027-events.md) | Accepted |
| [0028 What a customer wants: sorting messages into a closed list](0028-sorting.md) | Accepted |
| [0029 Speech in Polish over the phone: what a transcript does to a number](0029-speech.md) | Proposed |
| [0030 Changing the tables: Alembic, and SQL by hand where it has no function](0030-changing-tables.md) | Accepted |
