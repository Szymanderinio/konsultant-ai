"""The search of the service on the real Qdrant, with models made by hand."""

import asyncio
import threading
import time
import uuid
from collections.abc import AsyncGenerator

import pytest
from qdrant_client import AsyncQdrantClient

from konsultant_ai.config import Settings
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.index import replace
from konsultant_ai.retrieval.terms import TermsSearch

pytestmark = pytest.mark.integration

PZU = {"pzu-auto"}
# By meaning the first ones are the closest; only the last one has the word of the question.
CHUNKS = [
    *(Chunk("pzu-auto", f"zdanie {n}", pages=((0, n),)) for n in range(30)),
    Chunk("pzu-auto", "kradzież", pages=((0, 30),)),
    Chunk("uniqa-assistance", "kradzież"),
]
VECTORS = [[1.0, n / 10] for n in range(len(CHUNKS))]


def words_of(texts: list[str]) -> list[list[str]]:
    return [text.split() for text in texts]


@pytest.fixture
async def client() -> AsyncGenerator[AsyncQdrantClient]:
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=10)
    yield client
    await client.close()


@pytest.fixture
async def alias(client: AsyncQdrantClient) -> AsyncGenerator[str]:
    name = f"test-{uuid.uuid4().hex}"
    await replace(client, name, CHUNKS, VECTORS, words_of([chunk.text for chunk in CHUNKS]))
    yield name
    for collection in await collections(client, name):
        await client.delete_collection(collection)


async def collections(client: AsyncQdrantClient, alias: str) -> list[str]:
    everything = (await client.get_collections()).collections
    return [c.name for c in everything if c.name.startswith(alias)]


async def test_the_reranker_picks_five_of_twenty_chunks_found_by_meaning_and_by_words(
    client: AsyncQdrantClient, alias: str
) -> None:
    read: list[str] = []

    def points(question: str, texts: list[str]) -> list[float]:
        assert question == "kradzież"
        read.extend(texts)
        return [float(text == "kradzież") for text in texts]

    terms = TermsSearch(client, lambda texts: [[1.0, 0.0]] * len(texts), words_of, points, alias)

    found = await terms.chunks("kradzież", PZU)

    assert (len(read), len(set(read))) == (20, 20)
    assert (len(found), found[0]) == (5, CHUNKS[30])  # found by its word, last by meaning
    assert {chunk.document for chunk in found} == PZU


async def test_questions_at_once_use_the_models_one_at_a_time_and_do_not_block_the_loop(
    client: AsyncQdrantClient, alias: str
) -> None:
    busy = threading.Lock()

    def model() -> None:
        assert busy.acquire(blocking=False), "two threads in the models at once"
        time.sleep(0.05)
        busy.release()

    def encode(texts: list[str]) -> list[list[float]]:
        model()
        return [[1.0, 0.0]] * len(texts)

    def points(_question: str, texts: list[str]) -> list[float]:
        model()
        return [0.0] * len(texts)

    terms = TermsSearch(client, encode, words_of, points, alias)
    longest_gap = 0.0

    async def watch_the_loop() -> None:
        nonlocal longest_gap
        while True:
            start = time.perf_counter()
            await asyncio.sleep(0.001)
            longest_gap = max(longest_gap, time.perf_counter() - start)

    watcher = asyncio.create_task(watch_the_loop())
    found = await asyncio.gather(*(terms.chunks("kradzież", PZU) for _ in range(4)))
    watcher.cancel()

    assert [len(chunks) for chunks in found] == [5] * 4
    assert longest_gap < 0.045  # a model on the loop would hold it for 0.05 s


async def test_a_new_index_takes_the_name_of_the_old_one(
    client: AsyncQdrantClient, alias: str
) -> None:
    [old] = await collections(client, alias)

    await replace(client, alias, CHUNKS[:1], VECTORS[:1], [["nowe"]])

    [new] = await collections(client, alias)
    assert new != old
    assert (await client.count(alias)).count == 1


async def test_the_old_index_answers_when_the_new_one_was_not_finished(
    client: AsyncQdrantClient, alias: str
) -> None:
    before = await collections(client, alias)

    with pytest.raises(ValueError, match="shorter"):
        await replace(client, alias, CHUNKS, VECTORS[:2], [["słowo"]])
    with pytest.raises(Exception, match=r"(?i)vector|dimension"):  # refused by Qdrant half way
        await replace(client, alias, CHUNKS[:2], [[1.0, 0.0], [1.0]], [["a"], ["b"]])

    assert await collections(client, alias) == before
    assert (await client.count(alias)).count == len(CHUNKS)
