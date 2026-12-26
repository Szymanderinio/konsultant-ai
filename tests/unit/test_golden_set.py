"""The committed golden set keeps the M1 rules: counts, evidence, ids, pages and insurer scope."""

from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.golden import GOLDEN, load_golden, set_problems


def test_the_golden_set_meets_the_m1_rules() -> None:
    assert set_problems(load_golden(GOLDEN), load_sources(SOURCES)) == []
