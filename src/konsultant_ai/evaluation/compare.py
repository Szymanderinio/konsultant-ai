"""Compare embedding models and chunkers on the golden set, and write the table to the README.

For each answerable question the search ranks the chunks its insurer's customer may see, and the
answer is in the chunk that holds the whole quote. A quote that the chunker cut is in no chunk: that
question is a miss, not left out (decision 0010).

    make compare                                                   # the README table, overlap 90
    uv run --group embeddings python -m konsultant_ai.evaluation.compare --overlap 0   # print only

The first run downloads the models (several GB) and computes the vectors; later runs read them from
`data/cache/vectors/`.
"""

import argparse
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import cast

from konsultant_ai.corpus.blocks import load_blocks
from konsultant_ai.corpus.build import CONVERTED, SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.golden import GoldenItem, load_golden, normalize, search_scope
from konsultant_ai.evaluation.metrics import ndcg_at_k, recall_at_k, reciprocal_rank
from konsultant_ai.retrieval.chunking import CHUNKERS, OVERLAP, Chunk, cut
from konsultant_ai.retrieval.models import MODELS, encoder, token_counter
from konsultant_ai.retrieval.vectors import VectorStore, nearest

ROOT = Path(__file__).resolve().parents[3]
GOLDEN = ROOT / "eval" / "golden.jsonl"
README = ROOT / "README.md"
VECTORS = ROOT / "data" / "cache" / "vectors"
START, END = "<!-- make compare: start -->", "<!-- make compare: end -->"
K = 5


@dataclass(frozen=True, slots=True)
class Score:
    lang: str
    recall: float
    reciprocal_rank: float
    ndcg: float


def holds_answer(item: GoldenItem, chunk: Chunk) -> bool:
    if item.quote is None:
        return False
    return chunk.document == item.document and normalize(item.quote) in normalize(chunk.text)


def score(item: GoldenItem, ranking: list[Chunk]) -> Score:
    """The metrics of one question. With an overlap two chunks can hold the same quote; the higher
    one is the answer, and the copy below it neither helps nor hurts."""
    found = [str(place) for place in range(len(ranking))]
    good = next((str(p) for p, chunk in enumerate(ranking) if holds_answer(item, chunk)), None)
    grades = {} if good is None else {good: 1}
    return Score(
        lang=item.lang,
        recall=recall_at_k(found, set(grades), K),
        reciprocal_rank=reciprocal_rank(found, set(grades), K),
        ndcg=ndcg_at_k(found, grades, K),
    )


def table_row(model: str, chunker: str, chunks: int, scores: list[Score]) -> str:
    def share(lang: str) -> str:
        hits = [s.recall for s in scores if s.lang == lang]
        return f"{sum(hits):.0f} of {len(hits)}"

    n = len(scores)
    recall = sum(s.recall for s in scores)
    mrr = sum(s.reciprocal_rank for s in scores) / n
    ndcg = sum(s.ndcg for s in scores) / n
    return (
        f"| {model} | by {chunker} | {chunks} | {recall / n:.2f} ({recall:.0f} of {n}) "
        f"| {mrr:.2f} | {ndcg:.2f} | {share('pl')} | {share('en')} |"
    )


def put_table(readme: str, table: str) -> str:
    """The README with the text between the two markers replaced."""
    before, start, rest = readme.partition(START)
    _, end, after = rest.partition(END)
    if not (start and end):
        raise ValueError(f"the README has no `{START}` ... `{END}`")
    return f"{before}{START}\n\n{table}\n\n{END}{after}"


def compare(overlap: int) -> list[str]:
    sources = load_sources(SOURCES)
    documents = {source.id: load_blocks(CONVERTED, source.id) for source in sources}
    items = [item for item in load_golden(GOLDEN) if item.kind == "answerable"]
    count = token_counter()
    rows: list[str] = []
    for model in MODELS:
        file = VECTORS / f"{model.name.replace('/', '--')}-{model.revision[:8]}.sqlite"
        with VectorStore(file, encoder(model)) as store:
            questions = store.vectors([model.query_prefix + item.question for item in items])
            for name, chunker in CHUNKERS.items():
                chunks = cut(documents, chunker, overlap, count)
                vectors = store.vectors([model.passage_prefix + chunk.text for chunk in chunks])
                scores: list[Score] = []
                for item, question in zip(items, questions, strict=True):
                    scope = search_scope(item, sources)
                    allowed = [n for n, chunk in enumerate(chunks) if chunk.document in scope]
                    order = nearest(question, [vectors[n] for n in allowed])
                    scores.append(score(item, [chunks[allowed[n]] for n in order]))
                rows.append(table_row(model.name.split("/")[-1], name, len(chunks), scores))
                print(rows[-1], flush=True)
    return rows


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Compare embedding models and chunkers.")
    parser.add_argument("--overlap", type=int, default=OVERLAP, help="another value only prints")
    overlap = cast(int, parser.parse_args(argv).overlap)
    header = [
        "| Model | Cut | Chunks | recall@5 | MRR@5 | nDCG@5 | Polish | English |",
        "|---|---|---|---|---|---|---|---|",
    ]
    rows = compare(overlap)
    if overlap == OVERLAP:
        table = "\n".join([f"`make compare`, {date.today().isoformat()}:", "", *header, *rows])
        README.write_text(put_table(README.read_text(encoding="utf-8"), table), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
