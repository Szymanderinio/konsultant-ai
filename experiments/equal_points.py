"""Does the same question get the same 20 chunks every time? (decision 0017)

Every golden question is asked twice, on the index of the service and on one built again from the
same vectors: with the RRF of Qdrant, and with ours, where the lower id wins when points are equal.

    make index && uv run --group embeddings --group lemmas python experiments/equal_points.py
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import cast

from qdrant_client import AsyncQdrantClient, models

from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.golden import GOLDEN, load_golden, search_scope
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.index import (
    VECTOR,
    WORDS,
    build,
    by_meaning,
    by_words,
    chunk_of,
    search,
)
from konsultant_ai.retrieval.lemmas import lemmatizer, search_words
from konsultant_ai.retrieval.models import BGE_M3, encoder
from konsultant_ai.retrieval.terms import FOUND, INDEX, LIST, QDRANT_TIMEOUT_S

type Lists = list[list[models.Prefetch]]  # of each question
type Join = Callable[[AsyncQdrantClient, str, list[models.Prefetch], int], Awaitable[list[Chunk]]]


async def rrf_of_qdrant(
    client: AsyncQdrantClient, collection: str, searches: list[models.Prefetch], limit: int
) -> list[Chunk]:
    query = models.RrfQuery(rrf=models.Rrf(k=2))
    answer = await client.query_points(
        collection, prefetch=searches, query=query, limit=limit, with_payload=True
    )
    return [chunk_of(point.payload or {}) for point in answer.points]


def questions() -> Lists:
    items, sources = load_golden(GOLDEN), load_sources(SOURCES)
    texts = [item.question for item in items]
    read = zip(encoder(BGE_M3)(texts), search_words(texts, lemmatizer()), strict=True)
    scopes = [search_scope(item, sources) for item in items]
    return [
        [by_meaning(vector, scope, LIST), by_words(words, scope, LIST)]
        for (vector, words), scope in zip(read, scopes, strict=True)
    ]


async def copy(client: AsyncQdrantClient, collection: str) -> None:
    points, _ = await client.scroll(INDEX, limit=10_000, with_vectors=True, with_payload=True)
    points.sort(key=lambda point: cast(int, point.id))
    payloads = [point.payload or {} for point in points]
    vectors = [cast(dict[str, list[float]], point.vector)[VECTOR] for point in points]
    words = [cast(str, payload[WORDS]).split() for payload in payloads]
    await build(client, collection, [chunk_of(payload) for payload in payloads], vectors, words)


def differ(first: list[list[Chunk]], second: list[list[Chunk]]) -> str:
    pairs = list(zip(first, second, strict=True))
    order = sum(a != b for a, b in pairs)
    chunks = sum(set(a) != set(b) for a, b in pairs)
    return f"another order in {order}, other chunks in {chunks} of {len(pairs)} questions"


async def main() -> None:
    asked = questions()
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=QDRANT_TIMEOUT_S)
    again = f"equal-points-{uuid.uuid4().hex}"

    async def found(join: Join, collection: str) -> list[list[Chunk]]:
        return [await join(client, collection, lists, FOUND) for lists in asked]

    try:
        await copy(client, again)
        for name, join in {"RRF of Qdrant": rrf_of_qdrant, "our RRF": search}.items():
            first = await found(join, INDEX)
            print(f"{name}, the same index twice: {differ(first, await found(join, INDEX))}")
            print(f"{name}, the index built again: {differ(first, await found(join, again))}")
    finally:
        await client.delete_collection(again)
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
