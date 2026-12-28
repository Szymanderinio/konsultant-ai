"""The five searches of `make compare-search` on the real Qdrant: each one searches what it says.

The vectors, weights and dictionary forms are made by hand, so every order can be worked out.
"""

from collections.abc import AsyncGenerator

import pytest
from qdrant_client import AsyncQdrantClient

from konsultant_ai.config import Settings
from konsultant_ai.evaluation.compare_search import (
    AS_WRITTEN,
    LEMMAS,
    LEMMAS_DBSF,
    MEANING,
    TOKENS,
    qdrant_searches,
)
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.models import TokenWeights

pytestmark = pytest.mark.integration

A = Chunk("pzu-auto", "inny tekst")
B = Chunk("pzu-auto", "kradzieży tekst")
C = Chunk("pzu-auto", "kradzieżą kradzież")
QUESTION = "Kradzieżą?"
READ: dict[str, tuple[list[float], TokenWeights]] = {
    A.text: ([1.0, 0.0], {}),
    B.text: ([0.98, 0.2], {1: 0.9}),
    C.text: ([0.0, 1.0], {2: 0.5}),
    QUESTION: ([1.0, 0.0], {1: 1.0}),
}


@pytest.fixture
async def client() -> AsyncGenerator[AsyncQdrantClient]:
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=10)
    yield client
    await client.close()


async def test_each_search_joins_the_meaning_with_its_own_second_list(
    client: AsyncQdrantClient,
) -> None:
    def dictionary_forms(texts: list[str]) -> list[list[str]]:
        return [["kradzież" if w.startswith("kradzież") else w for w in t.split()] for t in texts]

    def encode(texts: list[str]) -> list[tuple[list[float], TokenWeights]]:
        return [READ[text] for text in texts]

    before = {c.name for c in (await client.get_collections()).collections}
    async with qdrant_searches(client, [A, B, C], encode, dictionary_forms) as searches:
        found = {name: await find(QUESTION, {"pzu-auto"}) for name, find in searches.items()}

    assert found == {
        MEANING: [A, B, C],
        AS_WRITTEN: [C, A, B],  # only C has "kradzieżą": 1/4 + 1/2, before 1/2 and 1/3
        LEMMAS: [C, B, A],  # C has the word twice, B once: 1/4 + 1/2, 1/3 + 1/3, 1/2
        # The scores themselves: B is almost as close as A and has the word, C is far away.
        LEMMAS_DBSF: [B, C, A],
        TOKENS: [B, A, C],  # only B shares token 1 with the question: 1/3 + 1/2
    }
    assert {c.name for c in (await client.get_collections()).collections} == before
