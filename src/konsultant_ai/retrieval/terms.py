"""The search of the service (decision 0017): a question and its documents in, five chunks out.

make index    # cut the documents, compute the vectors, replace the index the service reads
"""

import asyncio
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from qdrant_client import AsyncQdrantClient

from konsultant_ai.config import Settings
from konsultant_ai.corpus.blocks import load_blocks
from konsultant_ai.corpus.build import CONVERTED, SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.retrieval.chunking import Chunk, chunks_to_index
from konsultant_ai.retrieval.index import by_meaning, by_words, replace, search
from konsultant_ai.retrieval.lemmas import Lemmatize, lemmatizer, search_words
from konsultant_ai.retrieval.models import BGE_M3, encoder, token_counter
from konsultant_ai.retrieval.rerank import Points, top
from konsultant_ai.retrieval.vectors import Encode

INDEX = "terms"
LIST = 50  # chunks from each list before they are joined
FOUND = 20  # chunks that the reranker reads
SHOWN = 5  # chunks that the answering model reads
QDRANT_TIMEOUT_S = 30


class TermsSearch:
    """The models run in one thread of their own, never on the event loop. In several threads the
    first questions crash while a model still loads, and later ones are no faster (decision 0018).

    A cancelled question stops waiting at once; a model that already runs finishes, its result is
    dropped. The caller sets the deadline.
    """

    def __init__(
        self,
        client: AsyncQdrantClient,
        encode: Encode,
        lemmatize: Lemmatize,
        points: Points,
        index: str = INDEX,
    ) -> None:
        self._client: AsyncQdrantClient = client
        self._encode: Encode = encode
        self._lemmatize: Lemmatize = lemmatize
        self._points: Points = points
        self._index: str = index
        self._models: ThreadPoolExecutor = ThreadPoolExecutor(1, thread_name_prefix="models")

    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        vector, words = await self._in_models_thread(lambda: self._read(question))
        lists = [by_meaning(vector, documents, LIST), by_words(words, documents, LIST)]
        found = await search(self._client, self._index, lists, FOUND)
        return await self._in_models_thread(partial(top, question, found, self._points, SHOWN))

    async def load(self) -> None:
        """Load the models now: they load at their first use, and that would be a customer."""
        await self._in_models_thread(lambda: (self._read("OC"), self._points("OC", ["OC"])))

    def close(self) -> None:
        self._models.shutdown(wait=False, cancel_futures=True)

    def _read(self, question: str) -> tuple[list[float], list[str]]:
        [vector], [words] = self._encode([question]), search_words([question], self._lemmatize)
        return vector, words

    async def _in_models_thread[T](self, call: Callable[[], T]) -> T:
        return await asyncio.get_running_loop().run_in_executor(self._models, call)


def terms_chunks() -> list[Chunk]:
    """What goes into the index."""
    documents = {s.id: load_blocks(CONVERTED, s) for s in load_sources(SOURCES)}
    return chunks_to_index(documents, token_counter())


async def build_index() -> int:
    chunks = terms_chunks()
    texts = [chunk.text for chunk in chunks]
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=QDRANT_TIMEOUT_S)
    try:
        words = search_words(texts, lemmatizer())
        await replace(client, INDEX, chunks, encoder(BGE_M3)(texts), words)
        return (await client.count(INDEX)).count
    finally:
        await client.close()


def main() -> int:
    print(f"{asyncio.run(build_index())} chunks in the index {INDEX!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
