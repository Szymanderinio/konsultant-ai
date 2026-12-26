"""The three chunkers on the real documents. Needs `make corpus` first; the first run downloads the
tokenizer (17 MB)."""

import pytest

from konsultant_ai.evaluation.compare import holds_answer, load_benchmark
from konsultant_ai.retrieval.chunking import CHUNKERS, MAX_TOKENS, OVERLAP, cut
from konsultant_ai.retrieval.models import token_counter

pytestmark = pytest.mark.corpus

# Cutting by size loses one answer, the longest one (decision 0010).
CUT_QUOTES = {"size": {"q019"}}


@pytest.mark.parametrize("name", CHUNKERS)
def test_chunks_fit_and_hold_the_quotes_whole(name: str) -> None:
    benchmark = load_benchmark()
    count = token_counter()

    chunks = cut(benchmark.documents, CHUNKERS[name], OVERLAP, count)

    assert max(count(chunk.text) for chunk in chunks) <= MAX_TOKENS
    answerable = [item for item in benchmark.items if item.kind == "answerable"]
    lost = {i.id for i in answerable if not any(holds_answer(i, chunk) for chunk in chunks)}
    assert lost == CUT_QUOTES.get(name, set())
