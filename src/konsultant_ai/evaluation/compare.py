"""Compare embedding models and chunkers on the golden set, for docs/measurements.md.

For each answerable question the search ranks the chunks its insurer's customer may see, and the
answer is in the chunk that holds the whole quote. A quote that the chunker cut is in no chunk: that
question is a miss, not left out (decision 0010).

    make compare                                                   # writes the table, overlap 90
    uv run --group embeddings python -m konsultant_ai.evaluation.compare --overlap 0   # print only

The first run downloads the models (several GB) and computes the vectors; later runs read them from
`data/cache/vectors/`.
"""

import argparse
import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import cast

from konsultant_ai.corpus.blocks import Block, load_blocks
from konsultant_ai.corpus.build import CONVERTED, ROOT, SOURCES
from konsultant_ai.corpus.sources import Source, load_sources
from konsultant_ai.evaluation.golden import (
    GOLDEN,
    GoldenItem,
    load_golden,
    normalize,
    search_scope,
)
from konsultant_ai.evaluation.metrics import ndcg_at_k, recall_at_k, reciprocal_rank
from konsultant_ai.retrieval.chunking import CHUNKERS, OVERLAP, Chunk, CountTokens, cut
from konsultant_ai.retrieval.models import (
    MODELS,
    EmbeddingModel,
    encoder,
    token_counter,
    vector_file,
)
from konsultant_ai.retrieval.vectors import Vector, VectorStore, nearest

MEASUREMENTS = ROOT / "docs" / "measurements.md"
VECTORS = ROOT / "data" / "cache" / "vectors"
START, END = "<!-- make compare: start -->", "<!-- make compare: end -->"
K = 5
CANDIDATES = 50  # what a reranker will reorder (M3): it cannot find an answer that is lower


@dataclass(frozen=True, slots=True)
class Score:
    item: GoldenItem
    recall: float
    reciprocal_rank: float
    ndcg: float
    in_candidates: float


def holds_answer(item: GoldenItem, chunk: Chunk) -> bool:
    """The whole quote, under the variant the question names. Only the chunks of the index know
    their variant (`chunks_to_index`); for the others the quote decides."""
    if item.quote is None or chunk.document != item.document:
        return False
    if item.variant and chunk.variant and chunk.variant != item.variant:
        return False
    return normalize(item.quote) in normalize(chunk.text)


def score(item: GoldenItem, ranking: list[Chunk]) -> Score:
    """The metrics of one question. Two chunks can hold the same quote, from the overlap or because
    the document says it twice (16 of the 122 quotes); the higher one is the answer, and the copy
    below it neither helps nor hurts."""
    found = [str(place) for place in range(len(ranking))]
    good = next((str(p) for p, chunk in enumerate(ranking) if holds_answer(item, chunk)), None)
    grades = {} if good is None else {good: 1}
    return Score(
        item=item,
        recall=recall_at_k(found, set(grades), K),
        reciprocal_rank=reciprocal_rank(found, set(grades), K),
        ndcg=ndcg_at_k(found, grades, K),
        in_candidates=recall_at_k(found, set(grades), CANDIDATES),
    )


COLUMNS = [
    "Model", "Cut", "Chunks", "recall@5", "MRR@5", "nDCG@5",
    "Polish", "English", "OC statute", "AC, assistance", "in the first 50",
]  # fmt: skip
HEADER = (f"| {' | '.join(COLUMNS)} |", "|" + "---|" * len(COLUMNS))


def table_row(model: str, chunker: str, chunks: int, scores: list[Score]) -> str:
    """One line of the table. A question about the OC statute is one without an insurer."""

    def hits(values: list[float]) -> str:
        return f"{sum(values):.0f} of {len(values)}"

    n = len(scores)
    cells = [
        model,
        f"by {chunker}",
        str(chunks),
        f"{sum(s.recall for s in scores) / n:.2f} ({hits([s.recall for s in scores])})",
        f"{sum(s.reciprocal_rank for s in scores) / n:.2f}",
        f"{sum(s.ndcg for s in scores) / n:.2f}",
        hits([s.recall for s in scores if s.item.lang == "pl"]),
        hits([s.recall for s in scores if s.item.lang == "en"]),
        hits([s.recall for s in scores if s.item.insurer is None]),
        hits([s.recall for s in scores if s.item.insurer is not None]),
        hits([s.in_candidates for s in scores]),
    ]
    return f"| {' | '.join(cells)} |"


def put_table(page: str, table: str, start: str = START, end: str = END) -> str:
    """The page of the measurements with the text between the two markers replaced."""
    before, has_start, rest = page.partition(start)
    _, has_end, after = rest.partition(end)
    if not (has_start and has_end):
        raise ValueError(f"docs/measurements.md has no `{start}` ... `{end}`")
    return f"{before}{start}\n\n{table}\n\n{end}{after}"


@dataclass(frozen=True, slots=True)
class Benchmark:
    sources: list[Source]
    documents: dict[str, list[Block]]
    items: list[GoldenItem]


def load_benchmark() -> Benchmark:
    sources = load_sources(SOURCES)
    return Benchmark(
        sources=sources,
        documents={source.id: load_blocks(CONVERTED, source) for source in sources},
        items=load_golden(GOLDEN),
    )


def open_store(model: EmbeddingModel) -> VectorStore:
    return VectorStore(VECTORS / vector_file(model), encoder(model))


def rank(
    question: Vector, chunks: list[Chunk], vectors: list[Vector], scope: set[str]
) -> list[Chunk]:
    """The chunks of the documents in `scope`, the most similar to the question first."""
    allowed = [n for n, chunk in enumerate(chunks) if chunk.document in scope]
    order = nearest(question, [vectors[n] for n in allowed])
    return [chunks[allowed[n]] for n in order]


def compare(
    benchmark: Benchmark,
    models: Iterable[EmbeddingModel],
    overlap: int,
    count: CountTokens,
    open_store: Callable[[EmbeddingModel], VectorStore],
) -> Iterator[str]:
    """One table row per model and chunker, each as soon as it is ready."""
    items = [item for item in benchmark.items if item.kind == "answerable"]
    for model in models:
        with open_store(model) as store:
            questions = store.vectors([model.query_prefix + item.question for item in items])
            for name, chunker in CHUNKERS.items():
                chunks = cut(benchmark.documents, chunker, overlap, count)
                vectors = store.vectors([model.passage_prefix + chunk.text for chunk in chunks])
                scores = [
                    score(
                        item, rank(question, chunks, vectors, search_scope(item, benchmark.sources))
                    )
                    for item, question in zip(items, questions, strict=True)
                ]
                yield table_row(model.name.split("/")[-1], name, len(chunks), scores)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Compare embedding models and chunkers.")
    parser.add_argument("--overlap", type=int, default=OVERLAP, help="another value only prints")
    overlap = cast(int, parser.parse_args(argv).overlap)
    rows: list[str] = []
    for row in compare(load_benchmark(), MODELS, overlap, token_counter(), open_store):
        print(row, flush=True)
        rows.append(row)
    if overlap == OVERLAP:
        table = "\n".join([f"`make compare`, {date.today().isoformat()}:", "", *HEADER, *rows])
        page = MEASUREMENTS.read_text(encoding="utf-8")
        MEASUREMENTS.write_text(put_table(page, table), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
