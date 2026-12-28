"""The committed golden set keeps the M1 rules: counts, evidence, ids, pages and insurer scope."""

import re
from difflib import SequenceMatcher
from itertools import combinations

from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.compare_search import SHORT_QUERIES, of_a_few_words
from konsultant_ai.evaluation.golden import GOLDEN, GoldenItem, load_golden, normalize, set_problems


def test_the_golden_set_meets_the_m1_rules() -> None:
    assert set_problems(load_golden(GOLDEN), load_sources(SOURCES)) == []


def repeats(a: GoldenItem, b: GoldenItem) -> bool:
    """One quote is almost whole in the other. Four new questions that asked for an old fact shared
    0.97-1.0 of the words; the closest pair that asks for two facts shares 0.83."""
    if a.quote is None or b.quote is None or a.document != b.document:
        return False
    x, y = normalize(a.quote).split(), normalize(b.quote).split()
    same = SequenceMatcher(None, x, y, autojunk=False).find_longest_match().size
    return same / min(len(x), len(y)) >= 0.9


def test_no_two_questions_rest_on_the_same_quote() -> None:
    pairs = combinations(load_golden(GOLDEN), 2)
    assert [(a.id, b.id) for a, b in pairs if repeats(a, b)] == []


def test_an_answer_speaks_to_the_customer_not_about_them() -> None:
    about = [i.id for i in load_golden(GOLDEN) if re.search(r"\bklient", i.answer, re.IGNORECASE)]
    assert about == []


def test_every_short_query_has_a_few_words_and_a_question_with_an_answer() -> None:
    answerable = [item for item in load_golden(GOLDEN) if item.kind == "answerable"]
    short = of_a_few_words(answerable, SHORT_QUERIES.read_text(encoding="utf-8"))
    assert len({item.id for item in short}) == len(short) == 30
    assert all(2 <= len(item.question.split()) <= 6 for item in short)
