"""The committed golden set keeps the M1 rules: counts, evidence, ids, pages and insurer scope."""

from pathlib import Path

from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.golden import load_golden, set_problems

GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "golden.jsonl"


def test_the_golden_set_meets_the_m1_rules() -> None:
    assert set_problems(load_golden(GOLDEN), load_sources(SOURCES)) == []
