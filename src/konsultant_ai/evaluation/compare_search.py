"""Compare the ways to search on the golden set, for docs/measurements.md.

Every answerable question goes through four searches, one question at a time, and the first 20
chunks of each go through two rerankers. The chunks are cut by heading and the vectors come from
bge-m3, the best row of `make compare`.

    make compare-search            # writes the table
    make compare-search FIRST=5    # five questions, print only
    make compare-search SHORT=1    # the queries of a few keywords, print only

The first run downloads the models (several GB). The times are of the machine it runs on.
"""

import argparse
import asyncio
import json
import sys
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date
from math import ceil
from time import perf_counter
from typing import cast

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Fusion, FusionQuery, Prefetch

from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import ROOT
from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation.compare import MEASUREMENTS, Score, load_benchmark, put_table, score
from konsultant_ai.evaluation.golden import GoldenItem, search_scope
from konsultant_ai.evaluation.metrics import sign_test
from konsultant_ai.retrieval.chunking import Chunk, chunks_to_index
from konsultant_ai.retrieval.index import build, by_meaning, by_words, chunk_of, search
from konsultant_ai.retrieval.lemmas import Lemmatize, lemmatizer, search_words
from konsultant_ai.retrieval.models import BGE_M3, encoder, token_counter
from konsultant_ai.retrieval.rerank import RERANKERS, Points, reranker, top
from konsultant_ai.retrieval.terms import FOUND, LIST, QDRANT_TIMEOUT_S
from konsultant_ai.retrieval.vectors import Encode

START, END = "<!-- make compare-search: start -->", "<!-- make compare-search: end -->"
BY_QUESTION = ROOT / "data" / "cache" / "compare-search.json"
SHORT_QUERIES = ROOT / "eval" / "short-queries.jsonl"
WARM_UP = 2  # questions before the clock starts: the first calls of a model are slower

MEANING = "by meaning"
AS_WRITTEN = "+ BM25, words as written"
LEMMAS = "+ BM25, dictionary forms"
LEMMAS_DBSF = "+ BM25, dictionary forms, DBSF"
SEARCHES = (MEANING, AS_WRITTEN, LEMMAS, LEMMAS_DBSF)
CHOSEN = LEMMAS  # the search of the service (decision 0017): the rerankers are timed on its chunks

NO_RERANKER = "none"
RERANKER_MODELS = {model.name.split("/")[-1]: model for model in RERANKERS}
RERANKER_NAMES = tuple(RERANKER_MODELS)
BGE_NAME, QWEN3_NAME = RERANKER_NAMES

type Find = Callable[[str, set[str]], Awaitable[list[Chunk]]]  # question, documents -> chunks
type _Join = Callable[[AsyncQdrantClient, str, list[Prefetch], int], Awaitable[list[Chunk]]]
type _SecondList = Callable[[str, set[str]], list[Prefetch]]  # searched beside the meaning


@dataclass(frozen=True, slots=True)
class Row:
    search: str
    reranker: str


@dataclass(frozen=True, slots=True)
class Result:
    score: Score
    seconds: float


@dataclass(frozen=True, slots=True)
class Step:
    """One thing changed: what it adds to the simpler way."""

    name: str
    simpler: Row
    other: Row


# Written before the first run (decision 0017): a comparison picked after seeing the table proves
# nothing.
STEPS = (
    Step(
        "the bge reranker after the search by meaning",
        Row(MEANING, NO_RERANKER),
        Row(MEANING, BGE_NAME),
    ),
    Step(
        "BM25 beside the meaning, with the bge reranker",
        Row(MEANING, BGE_NAME),
        Row(LEMMAS, BGE_NAME),
    ),
    Step(
        "dictionary forms instead of words as written",
        Row(AS_WRITTEN, BGE_NAME),
        Row(LEMMAS, BGE_NAME),
    ),
    Step("DBSF instead of RRF", Row(LEMMAS, BGE_NAME), Row(LEMMAS_DBSF, BGE_NAME)),
    Step(
        "Qwen3 instead of bge after the search by meaning",
        Row(MEANING, BGE_NAME),
        Row(MEANING, QWEN3_NAME),
    ),
)


async def compare(
    items: list[GoldenItem],
    sources: list[Source],
    searches: Mapping[str, Find],
    rerankers: Mapping[str, Points],
    chosen: str,
) -> dict[Row, list[Result]]:
    """The score and the time of every question in every row.

    The searches find many of the same chunks, and the points of a chunk do not depend on the
    others, so a reranker reads each chunk once. It starts with the `chosen` search, where every
    chunk is new to it, and the time of that reading counts for the other searches too: they give
    it as many chunks, but of another length.
    """
    results: dict[Row, list[Result]] = {
        Row(name, model): [] for model in (NO_RERANKER, *rerankers) for name in searches
    }

    def add(row: Row, item: GoldenItem, chunks: list[Chunk], seconds: float) -> None:
        results[row].append(Result(score(item, chunks), seconds))

    for number, item in enumerate(items, start=1):
        if number % 10 == 0:
            print(f"question {number} of {len(items)}", file=sys.stderr, flush=True)
        scope = search_scope(item, sources)
        found: dict[str, list[Chunk]] = {}
        took: dict[str, float] = {}
        for name, find in searches.items():
            start = perf_counter()
            found[name] = await find(item.question, scope)
            took[name] = perf_counter() - start
            add(Row(name, NO_RERANKER), item, found[name], took[name])
        for model, points in rerankers.items():
            read = once(points)
            start = perf_counter()
            top(item.question, found[chosen], read, FOUND)
            reading = perf_counter() - start
            for name, chunks in found.items():
                ordered = top(item.question, chunks, read, FOUND)
                add(Row(name, model), item, ordered, took[name] + reading)
    return results


def once(points: Points) -> Points:
    """The same points, asking the model only about the texts it has not read yet."""
    known: dict[str, float] = {}

    def remembered(question: str, texts: list[str]) -> list[float]:
        new = [text for text in dict.fromkeys(texts) if text not in known]
        if new:
            known.update(zip(new, points(question, new), strict=True))
        return [known[text] for text in texts]

    return remembered


@asynccontextmanager
async def qdrant_searches(
    client: AsyncQdrantClient,
    chunks: list[Chunk],
    encode: Encode,
    lemmatize: Lemmatize,
    limit: int = FOUND,
) -> AsyncGenerator[dict[str, Find]]:
    """The four searches over the chunks, in two collections that are gone afterwards."""

    def as_written(texts: list[str]) -> list[list[str]]:
        return [text.split() for text in texts]

    texts = [chunk.text for chunk in chunks]
    vectors = encode(texts)
    run = uuid.uuid4().hex
    written, forms = f"compare-{run}-written", f"compare-{run}-forms"

    async def dbsf(
        client: AsyncQdrantClient, collection: str, searches: list[Prefetch], limit: int
    ) -> list[Chunk]:
        """Adds the scores themselves, each list first brought to the same scale."""
        query = FusionQuery(fusion=Fusion.DBSF)
        answer = await client.query_points(
            collection, prefetch=searches, query=query, limit=limit, with_payload=True
        )
        return [chunk_of(point.payload or {}) for point in answer.points]

    def way(collection: str, second: _SecondList, join: _Join = search) -> Find:
        async def find(question: str, documents: set[str]) -> list[Chunk]:
            [vector] = encode([question])
            lists = [by_meaning(vector, documents, LIST), *second(question, documents)]
            return await join(client, collection, lists, limit)

        return find

    def nothing(_question: str, _documents: set[str]) -> list[Prefetch]:
        return []

    def words(split: Lemmatize) -> _SecondList:
        return lambda question, documents: [
            by_words(search_words([question], split)[0], documents, LIST)
        ]

    try:
        await build(client, written, chunks, vectors, search_words(texts, as_written))
        await build(client, forms, chunks, vectors, search_words(texts, lemmatize))
        yield {
            MEANING: way(forms, nothing),
            AS_WRITTEN: way(written, words(as_written)),
            LEMMAS: way(forms, words(lemmatize)),
            LEMMAS_DBSF: way(forms, words(lemmatize), dbsf),
        }
    finally:
        await client.delete_collection(written)
        await client.delete_collection(forms)


COLUMNS = [
    "Search", "Reranker", "recall@5", "MRR@5", "OC statute", "AC, assistance",
    f"in the first {FOUND}", "p95, s",
]  # fmt: skip
HEADER = (f"| {' | '.join(COLUMNS)} |", "|" + "---|" * len(COLUMNS))


def p95(seconds: list[float]) -> float:
    """The time that 95 of 100 questions do not pass."""
    return sorted(seconds)[ceil(0.95 * len(seconds)) - 1]


def table_row(row: Row, results: list[Result]) -> str:
    """One line of the table. A question about the OC statute is one without an insurer."""

    def hits(values: list[float]) -> str:
        return f"{sum(values):.0f} of {len(values)}"

    scores = [result.score for result in results]
    recalls = [s.recall for s in scores]
    cells = [
        row.search,
        row.reranker,
        f"{sum(recalls) / len(scores):.2f} ({hits(recalls)})",
        f"{sum(s.reciprocal_rank for s in scores) / len(scores):.2f}",
        hits([s.recall for s in scores if s.item.insurer is None]),
        hits([s.recall for s in scores if s.item.insurer is not None]),
        hits([s.in_candidates for s in scores]),
        f"{p95([result.seconds for result in results]):.2f}",
    ]
    return f"| {' | '.join(cells)} |"


def step_line(step: Step, results: dict[Row, list[Result]]) -> str:
    """The questions whose answer is in the first 5 on one side only."""
    pairs = [
        (simpler.score.recall, other.score.recall)
        for simpler, other in zip(results[step.simpler], results[step.other], strict=True)
    ]
    gained = sum(other > simpler for simpler, other in pairs)
    lost = sum(simpler > other for simpler, other in pairs)
    p = sign_test(gained, lost)
    return f"- {step.name}: {gained} questions gained, {lost} lost, p = {p:.3f}"


def of_a_few_words(items: list[GoldenItem], lines: str) -> list[GoldenItem]:
    """The questions that have a short query, each asked with it; the right answer stays."""
    by_id = {item.id: item for item in items}
    queries = [cast(dict[str, str], json.loads(line)) for line in lines.splitlines()]
    return [by_id[q["id"]].model_copy(update={"question": q["phrase"]}) for q in queries]


async def measure(first: int | None, short: bool) -> dict[Row, list[Result]]:
    benchmark = load_benchmark()
    items = [item for item in benchmark.items if item.kind == "answerable"]
    if short:
        items = of_a_few_words(items, SHORT_QUERIES.read_text(encoding="utf-8"))
    items = items[:first]
    chunks = chunks_to_index(benchmark.documents, token_counter())
    rerankers = {name: reranker(model) for name, model in RERANKER_MODELS.items()}
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=QDRANT_TIMEOUT_S)
    try:
        encode, lemmatize = encoder(BGE_M3), lemmatizer()
        async with qdrant_searches(client, chunks, encode, lemmatize) as searches:
            await compare(items[:WARM_UP], benchmark.sources, searches, rerankers, CHOSEN)
            return await compare(items, benchmark.sources, searches, rerankers, CHOSEN)
    finally:
        await client.close()


def report(results: dict[Row, list[Result]]) -> str:
    """The text for docs/measurements.md: the table and the steps."""
    return "\n".join(
        [
            f"`make compare-search`, {date.today().isoformat()}:",
            "",
            *HEADER,
            *(table_row(row, of_row) for row, of_row in results.items()),
            "",
            "One thing changed at a time, answers in the first 5 (exact sign test):",
            "",
            *(step_line(step, results) for step in STEPS),
        ]
    )


def by_question(results: dict[Row, list[Result]]) -> str:
    """For every row and question: 1 / place of the answer in the first 5, and the seconds."""
    places = {
        f"{row.search} | {row.reranker}": {
            r.score.item.id: [r.score.reciprocal_rank, r.seconds] for r in of_row
        }
        for row, of_row in results.items()
    }
    return json.dumps(places, ensure_ascii=False)


def _at_least_one(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError(f"{number} is not at least 1")
    return number


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Compare the ways to search.")
    parser.add_argument(
        "--first", type=_at_least_one, help="only this many questions, and only print"
    )
    parser.add_argument("--short", action="store_true", help="the short queries, and only print")
    args = parser.parse_args(argv)
    first, short = cast(int | None, args.first), cast(bool, args.short)
    results = asyncio.run(measure(first, short))
    table = report(results)
    print(table)
    if first is None and not short:
        BY_QUESTION.parent.mkdir(parents=True, exist_ok=True)
        BY_QUESTION.write_text(by_question(results), encoding="utf-8")
        page = MEASUREMENTS.read_text(encoding="utf-8")
        MEASUREMENTS.write_text(put_table(page, table, START, END), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
