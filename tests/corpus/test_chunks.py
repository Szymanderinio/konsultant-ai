"""The three chunkers on the real documents. Needs `make corpus` first; the first run downloads the
tokenizer (17 MB)."""

from pathlib import Path

import pytest

from konsultant_ai.corpus.blocks import load_blocks
from konsultant_ai.corpus.build import CONVERTED, SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.compare import holds_answer
from konsultant_ai.evaluation.golden import load_golden
from konsultant_ai.retrieval.chunking import CHUNKERS, MAX_TOKENS, OVERLAP, cut
from konsultant_ai.retrieval.models import token_counter

pytestmark = pytest.mark.corpus

GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "golden.jsonl"
# Cutting by size loses one answer, the longest one (decision 0010).
CUT_QUOTES = {"size": {"q019"}, "paragraph": set[str](), "heading": set[str]()}


@pytest.mark.parametrize("name", CHUNKERS)
def test_chunks_fit_and_hold_the_quotes_whole(name: str) -> None:
    documents = {s.id: load_blocks(CONVERTED, s.id) for s in load_sources(SOURCES)}
    count = token_counter()

    chunks = cut(documents, CHUNKERS[name], OVERLAP, count)

    assert max(count(chunk.text) for chunk in chunks) <= MAX_TOKENS
    answerable = [item for item in load_golden(GOLDEN) if item.kind == "answerable"]
    lost = {i.id for i in answerable if not any(holds_answer(i, chunk) for chunk in chunks)}
    assert lost == CUT_QUOTES[name]
