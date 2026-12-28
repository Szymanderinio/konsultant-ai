# 0018 The models run in one thread, and a new index replaces the old one behind an alias

## Status

Accepted (2026-12-28) by the owner, with a server for the models to be measured in the GPU session (M9).

## Context

The service of M4 answers several customers at once and reads an index that stays. bge-m3, spaCy and the
reranker are blocking calls, so they may not run on the event loop (`docs/architecture.md`).

**Threads.** Eight questions at once, models on the owner's Mac (M3 Pro), `experiments/model_threads.py`,
2026-12-28. The time is for all eight questions, less is better, two runs each:

| Threads for the models | models loaded | nothing loaded yet |
|---|---|---|
| eight (`asyncio.to_thread` gives each call its own) | 11.8 s, 11.8 s | none of four runs finished: three got the error below, one hung |
| one | 11.9 s, 11.8 s | works: each `make index` and `make compare-search` starts so |

Large deployments keep the models on servers of their own, with a GPU, and put the questions of several customers
into one batch: [Pinecone](https://pinecone.io/blog/optimizing-retrieval-inference) on NVIDIA Triton, with separate
servers for questions and for documents. [Text Embeddings Inference](https://huggingface.co/docs/text-embeddings-inference/index)
does the batching ready-made. On this Mac one batch of the same eight questions took 11.2 s against 11.8 s one after
another (`experiments/model_threads.py`, 2026-12-28), so a server would win little here.

The error of the cold runs is "input and weight must have the same dtype, but got Half and Float". It
came only when several threads loaded the models at once; what in the libraries causes it was not looked into. With
loaded models more threads win nothing.

**The index.** `build` deletes the collection and writes it again, so for a minute the service would search an
empty index, and an interrupted run would leave half of one. Qdrant describes the production way: build a second
collection beside the first and switch the alias, "since all changes of aliases happen atomically, no concurrent
requests will be affected during the switch"
([Collection aliases](https://qdrant.tech/documentation/concepts/collections/#collection-aliases)).

## Decision

`TermsSearch` runs all the models in one thread of its own. `make index` builds a new collection, switches the
alias `terms` to it and deletes the old collection; when the build fails, the old index keeps answering.

## Alternatives

- `asyncio.to_thread` with a lock around the loading: works, and the threads still wait for one GPU.
- A server for the models (Text Embeddings Inference, vLLM): what a larger deployment does. One more service, and
  almost no gain on a laptop; measured on the rented GPU (M9).
- Rewriting the one collection in place: the empty minute above.

## Consequences

- The search gives the same five chunks as the row that `make compare-search` measured: 108 of 122, no question
  with its answer in another place (2026-12-28).
- Customers wait in a queue for the models. Eight questions at once took 11.8 s on this Mac, and a search has 10 s
  (`SEARCH_S`), so the last ones would hear "I can't answer right now". The GPU session (M9) measures how far a card shortens it.
- During a rebuild Qdrant holds two indexes: 634 chunks twice.
