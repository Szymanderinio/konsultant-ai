"""The chunks in Qdrant: search by meaning, by words, or by both joined with RRF.

Qdrant computes BM25 from the `words` field, which holds the dictionary forms from
`retrieval/lemmas.py` split at spaces (decision 0014). The caller sets the deadline.
"""

import uuid
from collections.abc import Iterable, Sequence
from itertools import batched
from typing import cast

from qdrant_client import AsyncQdrantClient, models

from konsultant_ai.retrieval.chunking import Chunk

VECTOR = "meaning"
WORDS = "words"
DOCUMENT = "document"
BATCH = 64
# 1/2 for the first place of a list, 1/3 for the second: a high place on one list is enough.
RRF = models.RrfQuery(rrf=models.Rrf(k=2))
# Adds the scores themselves, each list first brought to the same scale.
DBSF = models.FusionQuery(fusion=models.Fusion.DBSF)
type Fusion = models.RrfQuery | models.FusionQuery


async def build(
    client: AsyncQdrantClient,
    collection: str,
    chunks: Sequence[Chunk],
    vectors: Sequence[Sequence[float]],
    words: Iterable[list[str]],
) -> None:
    """Write the index from scratch: what the collection held before is gone."""
    points = [
        models.PointStruct(
            id=number,
            vector={VECTOR: list(vector)},
            payload={
                DOCUMENT: chunk.document,
                "text": chunk.text,
                "variant": chunk.variant,
                "pages": chunk.pages,
                "title": chunk.title,
                WORDS: " ".join(chunk_words),
            },
        )
        for number, (chunk, vector, chunk_words) in enumerate(
            zip(chunks, vectors, words, strict=True)
        )
    ]
    if await client.collection_exists(collection):
        await client.delete_collection(collection)
    await client.create_collection(
        collection,
        vectors_config={
            VECTOR: models.VectorParams(size=len(vectors[0]), distance=models.Distance.COSINE)
        },
    )
    await client.create_payload_index(collection, DOCUMENT, models.PayloadSchemaType.KEYWORD)
    await client.create_payload_index(
        collection,
        WORDS,
        models.TextIndexParams(
            type=models.TextIndexType.TEXT,
            tokenizer=models.TokenizerType.WHITESPACE,
            scoring=True,
        ),
    )
    for batch in batched(points, BATCH, strict=False):
        await client.upsert(collection, list(batch), wait=True)


async def replace(
    client: AsyncQdrantClient,
    alias: str,
    chunks: Sequence[Chunk],
    vectors: Sequence[Sequence[float]],
    words: Iterable[list[str]],
) -> None:
    """Build a new index beside the old one, then give it the name that the service reads.

    Qdrant changes aliases in one step, so a search always meets a whole index
    (https://qdrant.tech/documentation/concepts/collections/#switch-collection).
    """
    new = f"{alias}-{uuid.uuid4().hex}"
    try:
        await build(client, new, chunks, vectors, words)
    except BaseException:
        await client.delete_collection(new)
        raise
    aliases = (await client.get_aliases()).aliases
    old = [a.collection_name for a in aliases if a.alias_name == alias]
    drop = models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=alias))
    take = models.CreateAlias(collection_name=new, alias_name=alias)
    await client.update_collection_aliases(
        [*([drop] if old else []), models.CreateAliasOperation(create_alias=take)]
    )
    for collection in old:
        await client.delete_collection(collection)


def by_meaning(vector: Sequence[float], documents: set[str], limit: int) -> models.Prefetch:
    return models.Prefetch(query=list(vector), using=VECTOR, filter=_only(documents), limit=limit)


def by_words(words: list[str], documents: set[str], limit: int) -> models.Prefetch:
    query = models.TextQuery(text=" ".join(words))
    return models.Prefetch(query=query, using=WORDS, filter=_only(documents), limit=limit)


async def search(
    client: AsyncQdrantClient,
    collection: str,
    searches: list[models.Prefetch],
    limit: int,
    fusion: Fusion = RRF,
) -> list[Chunk]:
    """The best chunks of all the searches together; one search alone keeps its own order."""
    answer = await client.query_points(
        collection,
        prefetch=searches,
        query=fusion,
        limit=limit,
        with_payload=True,
    )
    return [_chunk(point.payload or {}) for point in answer.points]


def _only(documents: set[str]) -> models.Filter:
    match = models.MatchAny(any=sorted(documents))
    return models.Filter(must=[models.FieldCondition(key=DOCUMENT, match=match)])


def _chunk(payload: dict[str, object]) -> Chunk:
    document, text, variant = (cast(str, payload[key]) for key in (DOCUMENT, "text", "variant"))
    pages = cast(list[tuple[int, int]], payload["pages"])
    places = tuple((start, page) for start, page in pages)
    return Chunk(document, text, variant, places, cast(int, payload["title"]))
