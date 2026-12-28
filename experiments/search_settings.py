"""The settings of the service's search, measured (decisions 0010 and 0017).

    uv run --group embeddings --group lemmas python experiments/search_settings.py overlap
    uv run --group embeddings --group lemmas python experiments/search_settings.py depth
    uv run --group embeddings --group lemmas python experiments/search_settings.py paragraphs
    uv run --group embeddings --group lemmas python experiments/search_settings.py q020

overlap: how much of a chunk the next one repeats. depth: how many chunks the reranker reads.
paragraphs: every paragraph of the documents asked for by its number, with BM25 and without.
An id of a test question: the place of its answer on the way. Counted are the answers in the
first 5, more is better. Needs `make corpus`, `make up` and `make lemma-model`; up to 20 minutes on
a laptop.
"""

import argparse
import asyncio
import re
from collections import Counter
from itertools import pairwise
from typing import cast

from qdrant_client import AsyncQdrantClient

from konsultant_ai.config import Settings
from konsultant_ai.corpus.blocks import Block
from konsultant_ai.evaluation.compare import Benchmark, holds_answer, load_benchmark, score
from konsultant_ai.evaluation.compare_search import (
    CHOSEN,
    MEANING,
    Find,
    once,
    qdrant_searches,
)
from konsultant_ai.evaluation.golden import GoldenItem, search_scope
from konsultant_ai.evaluation.metrics import sign_test
from konsultant_ai.retrieval.chunking import OVERLAP, Chunk, chunks_to_index
from konsultant_ai.retrieval.lemmas import Lemmatize, lemmatizer
from konsultant_ai.retrieval.models import BGE_M3, encoder, token_counter
from konsultant_ai.retrieval.rerank import BGE, Points, reranker, top
from konsultant_ai.retrieval.terms import FOUND
from konsultant_ai.retrieval.vectors import Encode

OVERLAPS = (0, 180)
DEPTHS = (5, 10, 15, 30, 50)
PARAGRAPH = re.compile(r"^(?:§\s*(\d+[a-z]*)|Art\.\s*(\d+[a-z]*))\b")
ASKED = {
    "oc-ustawa": "Co mówi art. {} ustawy o ubezpieczeniach obowiązkowych?",
    "pzu-auto": "Co mówi § {} OWU PZU Auto?",
    "allianz-ac": "Co mówi § {} OWU autocasco?",
    "allianz-assistance": "Co mówi § {} OWU assistance?",
    "uniqa-assistance": "Co mówi § {} OWU assistance?",
}

type Hits = dict[str, bool]  # question -> the answer is in the first 5


class Bench:
    """The models, the questions and a Qdrant client, loaded once for a run."""

    def __init__(self, client: AsyncQdrantClient) -> None:
        self.client: AsyncQdrantClient = client
        self.data: Benchmark = load_benchmark()
        self.items: list[GoldenItem] = [i for i in self.data.items if i.kind == "answerable"]
        self.encode: Encode = encoder(BGE_M3)
        self.lemmatize: Lemmatize = lemmatizer()
        self.points: Points = reranker(BGE)

    def chunks(self, overlap: int = OVERLAP) -> list[Chunk]:
        return chunks_to_index(self.data.documents, token_counter(), overlap)

    async def hits(self, find: Find, items: list[GoldenItem]) -> Hits:
        return {
            item.id: in_first_5(
                item, top(item.question, await self.found(find, item), self.points, FOUND)
            )
            for item in items
        }

    async def found(self, find: Find, item: GoldenItem) -> list[Chunk]:
        return await find(item.question, search_scope(item, self.data.sources))


def in_first_5(item: GoldenItem, ranking: list[Chunk]) -> bool:
    return score(item, ranking).recall > 0


def against(name: str, hits: Hits, now: Hits) -> str:
    gained = sum(hits[key] and not now[key] for key in hits)
    lost = sum(now[key] and not hits[key] for key in hits)
    p = sign_test(gained, lost)
    return f"{name}: {sum(hits.values())} of {len(hits)}; {gained} gained, {lost} lost, p = {p:.3f}"


async def overlap(bench: Bench) -> None:
    now: Hits = {}
    for size in (OVERLAP, *OVERLAPS):
        chunks = bench.chunks(size)
        cut = [i.id for i in bench.items if not any(holds_answer(i, c) for c in chunks)]
        async with qdrant_searches(bench.client, chunks, bench.encode, bench.lemmatize) as ways:
            hits = await bench.hits(ways[CHOSEN], bench.items)
        now = now or hits
        print(against(f"overlap {size}", hits, now), flush=True)
        print(f"  {len(chunks)} chunks, quotes that no chunk holds whole: {cut}", flush=True)


async def depth(bench: Bench) -> None:
    hits: dict[int, Hits] = {size: {} for size in (FOUND, *DEPTHS)}
    given: Counter[int] = Counter()
    async with qdrant_searches(
        bench.client, bench.chunks(), bench.encode, bench.lemmatize, limit=max(DEPTHS)
    ) as ways:
        for item in bench.items:
            found = await bench.found(ways[CHOSEN], item)
            read = once(bench.points)  # the points of a chunk do not depend on the others
            for size in sorted(hits, reverse=True):
                hits[size][item.id] = in_first_5(item, top(item.question, found[:size], read, size))
                given[size] += any(holds_answer(item, chunk) for chunk in found[:size])
    for size in sorted(hits):
        print(against(f"{size} chunks", hits[size], hits[FOUND]))
        print(f"  the right chunk is among them for {given[size]}", flush=True)


def paragraph_questions(bench: Bench) -> list[GoldenItem]:
    """One question per paragraph; the right chunk is the one where the paragraph starts."""
    publishers = {source.id: source.publisher for source in bench.data.sources}
    starts = [
        (document, number, start)
        for document in ASKED
        for number, start in paragraph_starts(bench.data.documents[document])
    ]
    times = Counter((document, number) for document, number, _ in starts)
    once = [each for each in starts if times[each[:2]] == 1]
    return [
        GoldenItem(
            id=f"q{place:03}", lang="pl", kind="answerable",
            question=ASKED[document].format(number), document=document, page=1, quote=start,
            answer="The text of the paragraph.",
            insurer=None if document == "oc-ustawa" else publishers[document],
        )
        for place, (document, number, start) in enumerate(once)
    ]  # fmt: skip


def paragraph_starts(blocks: list[Block]) -> list[tuple[str, str]]:
    return [
        (cast(str, match[1] or match[2]), f"{block.text} {after.text}"[:80])
        for block, after in pairwise(blocks)
        if (match := PARAGRAPH.match(block.text))
    ]


async def paragraphs(bench: Bench) -> None:
    chunks = bench.chunks()
    asked = [i for i in paragraph_questions(bench) if any(holds_answer(i, c) for c in chunks)]
    hits: dict[str, Hits] = {MEANING: {}, CHOSEN: {}}
    async with qdrant_searches(bench.client, chunks, bench.encode, bench.lemmatize) as ways:
        for item in asked:
            read = once(bench.points)
            for way, found in hits.items():
                ranking = top(item.question, await bench.found(ways[way], item), read, FOUND)
                found[item.id] = in_first_5(item, ranking)
    for way in hits:
        print(against(way, hits[way], hits[MEANING]))


async def places(bench: Bench, question: str) -> None:
    item = next(item for item in bench.items if item.id == question)
    async with qdrant_searches(bench.client, bench.chunks(), bench.encode, bench.lemmatize) as ways:
        for way in (MEANING, CHOSEN):
            found = await bench.found(ways[way], item)
            ranking = top(item.question, found, bench.points, FOUND)
            print(f"{way}: place {place(item, found)}, after the reranker {place(item, ranking)}")


def place(item: GoldenItem, ranking: list[Chunk]) -> int | None:
    """From 1; None when the answer is not among the chunks found."""
    return next((n for n, chunk in enumerate(ranking, 1) if holds_answer(item, chunk)), None)


async def main() -> None:
    runs = {"overlap": overlap, "depth": depth, "paragraphs": paragraphs}
    parser = argparse.ArgumentParser(description="Measure a setting of the search.")
    parser.add_argument("what", help=f"{', '.join(runs)} or the id of a question")
    what = cast(str, parser.parse_args().what)
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=30)
    try:
        bench = Bench(client)
        await (runs[what](bench) if what in runs else places(bench, what))
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
