"""The index in the real Qdrant (`make up` first): meaning, words and the insurer's scope.

Vectors have two numbers and the words are given by hand, so every order can be worked out.
"""

import uuid
from collections.abc import AsyncGenerator

import pytest
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Prefetch

from konsultant_ai.config import Settings
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.index import build, by_meaning, by_words, search

pytestmark = pytest.mark.integration

TOWING = Chunk("pzu-auto", "Holujemy do 150 km.", "SUPER", ((0, 7), (9, 8)), 9, (12,))
THEFT = Chunk("pzu-auto", "Kradzież zgłoś policji.")
CAR = Chunk("pzu-auto", "Auto zastępcze na 5 dni.")
UNIQA = Chunk("uniqa-assistance", "Holujemy do 500 km.", "WARIANT VIP EXTRA")
CHUNKS = [TOWING, THEFT, CAR, UNIQA]
VECTORS = [[1.0, 0.0], [8.0, 6.0], [0.0, 1.0], [1.0, 0.0]]  # a longer vector is no closer
WORDS = [["holować", "km"], ["kradzież", "§13"], ["auto", "zastępczy", "13"], ["holować", "km"]]
PZU = {"pzu-auto"}


@pytest.fixture
async def client() -> AsyncGenerator[AsyncQdrantClient]:
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=10)
    yield client
    await client.close()


@pytest.fixture
async def index(client: AsyncQdrantClient) -> AsyncGenerator[str]:
    name = f"test-{uuid.uuid4().hex}"
    await build(client, name, CHUNKS, VECTORS, WORDS)
    yield name
    await client.delete_collection(name)


async def test_search_by_meaning_orders_by_similarity_and_returns_whole_chunks(
    client: AsyncQdrantClient, index: str
) -> None:
    found = await search(client, index, [by_meaning([1.0, 0.0], PZU, 10)], 10)
    assert found == [TOWING, THEFT, CAR]


async def test_search_by_words_finds_only_chunks_that_share_a_word(
    client: AsyncQdrantClient, index: str
) -> None:
    # "§13" stays one word: a tokenizer that drops the sign would also find the 13 of CAR.
    assert await search(client, index, [by_words(["§13", "nie"], PZU, 10)], 10) == [THEFT]


async def test_hybrid_search_adds_the_points_of_both_lists(
    client: AsyncQdrantClient, index: str
) -> None:
    # By meaning: TOWING, THEFT, CAR. By words: CAR alone. Third and first beat second and nothing:
    # RRF gives CAR 1/4 + 1/2, TOWING 1/2, THEFT 1/3.
    searches = [by_meaning([1.0, 0.0], PZU, 10), by_words(["zastępczy"], PZU, 10)]
    assert await search(client, index, searches, 10) == [CAR, TOWING, THEFT]
    assert await search(client, index, searches, 1) == [CAR]


async def test_first_on_one_list_beats_fourth_on_both(
    client: AsyncQdrantClient, index: str
) -> None:
    # By meaning: a, b, c, d, e. By words: e, c, b, d. With k=2 "a" gets 1/2 and "d" 1/5 + 1/5;
    # with the usual k=60 "d" would win.
    chunks = [Chunk("pzu-auto", name) for name in "abcde"]
    vectors = [[1.0, 0.0], [0.9, 0.1], [0.8, 0.2], [0.7, 0.3], [0.6, 0.4]]
    words = [list(letters) for letters in ("fghi", "xyjk", "xyzl", "xmno", "xyzw")]
    await build(client, index, chunks, vectors, words)

    searches = [by_meaning([1.0, 0.0], PZU, 10), by_words(["x", "y", "z", "w"], PZU, 10)]
    found = [chunk.text for chunk in await search(client, index, searches, 10)]

    assert found.index("a") < found.index("d")


async def test_equal_points_give_the_same_order_every_time(
    client: AsyncQdrantClient, index: str
) -> None:
    # Each of the 40 chunks has one word of the question, so BM25 gives all of them the same score.
    # By meaning the last one is first: it has 1/2 there, as much as the first one by words.
    names = [f"{n:02}" for n in range(40)]
    chunks = [Chunk("pzu-auto", name) for name in names]
    vectors = [[1.0, 39.0 - n] for n in range(40)]
    await build(client, index, chunks, vectors, [["x"]] * 40)
    words, meaning = by_words(["x"], PZU, 40), by_meaning([1.0, 0.0], PZU, 1)

    async def found(searches: list[Prefetch]) -> list[str]:
        return [chunk.text for chunk in await search(client, index, searches, 40)]

    for _ in range(5):
        assert await found([words]) == names
        # 39: 1/2 + 1/41; 00: 1/2.
        assert await found([meaning, words]) == ["39", *names[:-1]]


@pytest.mark.parametrize("documents", [PZU, {"uniqa-assistance"}, {"allianz-ac"}])
async def test_a_question_never_gets_a_chunk_from_outside_its_documents(
    client: AsyncQdrantClient, index: str, documents: set[str]
) -> None:
    searches = [by_meaning([1.0, 0.0], documents, 10), by_words(["holować"], documents, 10)]
    found = await search(client, index, searches, 10)
    assert set(found) == {chunk for chunk in CHUNKS if chunk.document in documents}


async def test_a_question_without_words_is_still_answered_by_meaning(
    client: AsyncQdrantClient, index: str
) -> None:
    searches = [by_meaning([0.0, 1.0], PZU, 10), by_words([], PZU, 10)]
    assert await search(client, index, searches, 1) == [CAR]


async def test_building_again_replaces_the_old_chunks(
    client: AsyncQdrantClient, index: str
) -> None:
    await build(client, index, [THEFT], [[1.0, 0.0]], [["kradzież"]])
    assert await search(client, index, [by_meaning([1.0, 0.0], PZU, 10)], 10) == [THEFT]


async def test_lists_of_different_lengths_are_refused_before_the_old_index_is_deleted(
    client: AsyncQdrantClient, index: str
) -> None:
    with pytest.raises(ValueError, match="shorter"):
        await build(client, index, CHUNKS, VECTORS[:2], WORDS)
    assert len(await search(client, index, [by_meaning([1.0, 0.0], PZU, 10)], 10)) == 3
