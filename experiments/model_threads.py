"""Eight questions at once: each model call in its own thread, all in one, or one batch of all the
questions, as a server for models would make it (decision 0018).

uv run --group embeddings python experiments/model_threads.py         # models loaded: the times
uv run --group embeddings python experiments/model_threads.py cold    # nothing loaded

The cold run crashes or never ends: stop it after a minute.
"""

import asyncio
import importlib
import sys
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Protocol, cast

from konsultant_ai.evaluation.compare import load_benchmark
from konsultant_ai.retrieval.chunking import chunks_to_index
from konsultant_ai.retrieval.models import BGE_M3, DTYPE, encoder, token_counter
from konsultant_ai.retrieval.rerank import BGE, reranker
from konsultant_ai.retrieval.terms import FOUND

AT_ONCE = 8
PAIRS_AT_ONCE = 32  # of the 160 pairs; all at once took longer


class _Pairs(Protocol):
    def predict(self, pairs: list[tuple[str, str]], *, batch_size: int) -> object: ...


class _Library(Protocol):
    def CrossEncoder(self, name: str, *, revision: str, model_kwargs: dict[str, str]) -> _Pairs: ...


async def main(cold: bool) -> None:
    benchmark = load_benchmark()
    texts = [chunk.text for chunk in chunks_to_index(benchmark.documents, token_counter())[:FOUND]]
    questions = [item.question for item in benchmark.items[:AT_ONCE]]
    encode, points = encoder(BGE_M3), reranker(BGE)
    loop = asyncio.get_running_loop()

    async def answer(question: str, threads: ThreadPoolExecutor) -> None:
        await loop.run_in_executor(threads, encode, [question])
        await loop.run_in_executor(threads, points, question, texts)

    if not cold:
        await answer(questions[0], ThreadPoolExecutor(1))
    for threads in (AT_ONCE,) if cold else (1, AT_ONCE, 1, AT_ONCE):
        start = perf_counter()
        pool = ThreadPoolExecutor(threads)
        await asyncio.gather(*(answer(question, pool) for question in questions))
        print(f"threads: {threads}, all {AT_ONCE} questions: {perf_counter() - start:.1f} s")
    if not cold:
        library = cast(_Library, cast(object, importlib.import_module("sentence_transformers")))
        pairs_reader = library.CrossEncoder(
            BGE.name, revision=BGE.revision, model_kwargs={"dtype": DTYPE}
        )
        pairs = [(question, text) for question in questions for text in texts]
        _ = pairs_reader.predict(pairs[:1], batch_size=1)  # loads the model
        for _ in range(2):
            start = perf_counter()
            _ = encode(questions)
            _ = pairs_reader.predict(pairs, batch_size=PAIRS_AT_ONCE)
            print(f"one batch, all {AT_ONCE} questions: {perf_counter() - start:.1f} s")


if __name__ == "__main__":
    asyncio.run(main(cold=sys.argv[1:] == ["cold"]))
