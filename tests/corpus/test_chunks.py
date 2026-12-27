"""The three chunkers on the real documents. Needs `make corpus` first; the first run downloads the
tokenizer (17 MB)."""

import pytest

from konsultant_ai.evaluation.compare import holds_answer, load_benchmark
from konsultant_ai.retrieval.chunking import CHUNKERS, MAX_TOKENS, OVERLAP, cut
from konsultant_ai.retrieval.models import token_counter

pytestmark = pytest.mark.corpus


@pytest.mark.parametrize("name", CHUNKERS)
def test_chunks_fit_and_hold_the_quotes_whole(name: str) -> None:
    benchmark = load_benchmark()
    count = token_counter()

    chunks = cut(benchmark.documents, CHUNKERS[name], OVERLAP, count)

    assert max(count(chunk.text) for chunk in chunks) <= MAX_TOKENS
    answerable = [item for item in benchmark.items if item.kind == "answerable"]
    lost = {i.id for i in answerable if not any(holds_answer(i, chunk) for chunk in chunks)}
    assert lost == set()


def test_every_chunk_of_the_allianz_variants_says_which_one_it_is_about() -> None:
    blocks = load_benchmark().documents["allianz-assistance"]
    start, end = (
        next(n for n, block in enumerate(blocks) if block.text.startswith(chapter))
        for chapter in ("§10.", "§13.")
    )

    chunks = CHUNKERS["heading"](blocks[start:end], MAX_TOKENS, OVERLAP, token_counter())

    assert len(chunks) > 30
    names = (
        "Wariant Assistance Podstawowy",
        "Wariant Assistance Standard",
        "Wariant Assistance Plus",
    )
    assert [chunk[:60] for chunk in chunks if not any(name in chunk for name in names)] == []
