"""Ranking metrics on cases small enough to compute by hand, and against trec_eval."""

import random

import ir_measures
import pytest
from ir_measures import RR, R, nDCG

from konsultant_ai.evaluation.metrics import ndcg_at_k, recall_at_k, reciprocal_rank

FOUND = ["f12", "f31", "f07", "f02", "f19", "f60"]


# recall@k: which share of the good chunks is in the first k results


def test_recall_is_1_when_the_only_good_chunk_is_in_the_first_k() -> None:
    assert recall_at_k(FOUND, {"f07"}, k=5) == 1.0


def test_recall_counts_place_k_and_ignores_the_next_one() -> None:
    assert recall_at_k(FOUND, {"f19"}, k=5) == 1.0
    assert recall_at_k(FOUND, {"f60"}, k=5) == 0.0


def test_recall_is_a_share_when_several_chunks_are_good() -> None:
    assert recall_at_k(FOUND, {"f07", "f99"}, k=5) == 0.5


def test_recall_is_0_when_no_chunk_is_good() -> None:
    # The chunker cut the quote in two: no chunk holds it whole, so the question is lost.
    assert recall_at_k(FOUND, set(), k=5) == 0.0


# reciprocal rank: 1 / place of the first good chunk; MRR is its mean over the questions


def test_reciprocal_rank_is_one_over_the_place() -> None:
    assert reciprocal_rank(FOUND, {"f12"}, k=5) == 1.0
    assert reciprocal_rank(FOUND, {"f31"}, k=5) == 0.5
    assert reciprocal_rank(FOUND, {"f19"}, k=5) == 0.2


def test_reciprocal_rank_looks_only_at_the_first_good_chunk() -> None:
    assert reciprocal_rank(FOUND, {"f31", "f07"}, k=5) == 0.5


def test_reciprocal_rank_is_0_past_the_first_k() -> None:
    assert reciprocal_rank(FOUND, {"f60"}, k=5) == 0.0


# nDCG@k: points divided by log2(place + 1), relative to the best possible order


def test_ndcg_of_one_good_chunk_depends_on_its_place() -> None:
    assert ndcg_at_k(FOUND, {"f12": 1}, k=5) == 1.0
    assert ndcg_at_k(FOUND, {"f07": 1}, k=5) == pytest.approx(0.5)  # 1 / log2(4)
    assert ndcg_at_k(FOUND, {"f60": 1}, k=5) == 0.0


def test_ndcg_drops_when_a_partial_answer_is_above_the_full_one() -> None:
    grades = {"f07": 2, "f12": 1}
    assert ndcg_at_k(["f07", "f12"], grades, k=5) == 1.0
    assert ndcg_at_k(["f12", "f07"], grades, k=5) == pytest.approx(0.8597, abs=1e-4)


def test_ndcg_counts_a_good_chunk_that_was_not_found() -> None:
    # f12 is missing: 2 points out of 2 + 1 / log2(3) = 2.6309
    assert ndcg_at_k(["f07", "f01"], {"f07": 2, "f12": 1}, k=5) == pytest.approx(0.7602, abs=1e-4)


def test_ndcg_is_1_when_the_first_k_are_full_even_if_more_chunks_are_good() -> None:
    assert ndcg_at_k(["f01", "f02"], {"f01": 1, "f02": 1, "f03": 1}, k=2) == 1.0


def test_ndcg_is_0_when_no_chunk_is_good() -> None:
    assert ndcg_at_k(FOUND, {}, k=5) == 0.0


# the same numbers as trec_eval, the reference tool of information retrieval, called by ir-measures


def test_metrics_equal_trec_eval_on_random_rankings() -> None:
    rng = random.Random(4)  # noqa: S311 - test data, not a secret
    chunks = [f"f{n:02d}" for n in range(30)]
    grades: dict[str, dict[str, int]] = {}
    found: dict[str, list[str]] = {}
    for n in range(300):
        good = rng.sample(chunks, rng.randint(1, 4))
        grades[f"q{n}"] = {chunk: rng.choice([1, 2]) for chunk in good}
        found[f"q{n}"] = rng.sample(chunks, 10)
    # trec_eval orders results by score: the first one gets the highest.
    run = {q: {chunk: -float(i) for i, chunk in enumerate(f)} for q, f in found.items()}
    expected = {
        (row.query_id, str(row.measure)): row.value
        for row in ir_measures.iter_calc([R @ 5, RR @ 5, nDCG @ 5], grades, run)  # pyright: ignore[reportUnknownMemberType] - half-typed library
    }
    ours: dict[tuple[str, str], float] = {}
    for q in grades:
        ours[q, "R@5"] = recall_at_k(found[q], set(grades[q]), k=5)
        ours[q, "RR@5"] = reciprocal_rank(found[q], set(grades[q]), k=5)
        ours[q, "nDCG@5"] = ndcg_at_k(found[q], grades[q], k=5)
    assert len(expected) == 900
    assert ours == pytest.approx(expected)
