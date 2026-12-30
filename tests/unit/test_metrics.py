"""Ranking metrics on cases small enough to compute by hand, and against scikit-learn."""

import random
from typing import cast

import pytest
from scipy.stats import binomtest  # pyright: ignore[reportMissingTypeStubs, reportUnknownVariableType] - scipy ships no types
from sklearn.metrics import (  # pyright: ignore[reportMissingTypeStubs] - scikit-learn ships no types
    cohen_kappa_score,  # pyright: ignore[reportUnknownVariableType]
    label_ranking_average_precision_score,  # pyright: ignore[reportUnknownVariableType]
    ndcg_score,  # pyright: ignore[reportUnknownVariableType]
    recall_score,  # pyright: ignore[reportUnknownVariableType]
)

from konsultant_ai.evaluation.metrics import (
    cohen_kappa,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
    sign_test,
)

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


# the same numbers as scikit-learn, on rankings nobody picked by hand


def test_metrics_equal_scikit_learn_on_random_rankings() -> None:
    rng = random.Random(4)  # noqa: S311 - test data, not a secret
    chunks = [f"f{n:02d}" for n in range(30)]
    # scikit-learn takes numbers per result instead of ids: the first result has the highest score.
    scores = [-place for place in range(len(chunks))]
    in_top_5 = [place < 5 for place in range(len(chunks))]
    for _ in range(300):
        found = rng.sample(chunks, len(chunks))
        grades = {chunk: rng.choice([1, 2]) for chunk in rng.sample(chunks, rng.randint(1, 4))}
        points = [grades.get(chunk, 0) for chunk in found]
        assert recall_at_k(found, set(grades), k=5) == pytest.approx(
            recall_score([p > 0 for p in points], in_top_5)
        )
        assert ndcg_at_k(found, grades, k=5) == pytest.approx(ndcg_score([points], [scores], k=5))
        # scikit-learn has no MRR. This metric equals 1 / place when one chunk is good; the cut at k
        # and several good chunks are in the hand-computed cases above.
        only = rng.choice(chunks)
        assert reciprocal_rank(found, {only}, k=len(found)) == pytest.approx(
            label_ranking_average_precision_score([[chunk == only for chunk in found]], [scores])
        )


def test_ndcg_is_0_when_every_grade_is_0() -> None:
    assert ndcg_at_k(FOUND, {"f12": 0}, k=5) == 0.0


# sign test: how often chance alone splits the questions that differ at least this unevenly


def test_the_sign_test_by_hand() -> None:
    assert sign_test(6, 0) == pytest.approx(2 / 2**6)  # all six one way, or all the other
    assert sign_test(4, 1) == sign_test(1, 4) == pytest.approx(2 * (1 + 5) / 2**5)
    assert sign_test(3, 3) == 1.0
    assert sign_test(0, 0) == 1.0


def test_the_sign_test_agrees_with_scipy() -> None:
    for a in range(16):
        for b in range(1, 16):
            expected = cast(float, binomtest(a, a + b, 0.5).pvalue)
            assert sign_test(a, b) == pytest.approx(expected)


# Cohen's kappa: agreement beyond chance


def test_kappa_by_hand() -> None:
    # 8 of 10 the same. Chance: 0.6 * 0.6 + 0.4 * 0.4 = 0.52, so (0.8 - 0.52) / 0.48.
    ours = [True] * 6 + [False] * 4
    theirs = [True] * 5 + [False, True] + [False] * 3
    assert cohen_kappa(ours, theirs) == pytest.approx(0.28 / 0.48)


def test_a_judge_that_always_says_good_gets_nothing_for_its_27_of_30() -> None:
    assert cohen_kappa([True] * 27 + [False] * 3, [True] * 30) == 0.0
    assert cohen_kappa([True] * 30, [True] * 30) == 0.0


def test_kappa_agrees_with_scikit_learn() -> None:
    chance = random.Random(8)  # noqa: S311 - test data, not a secret
    for _ in range(50):
        ours = [chance.random() < 0.6 for _ in range(30)]
        theirs = [one if chance.random() < 0.7 else not one for one in ours]
        expected = cohen_kappa_score(ours, theirs)
        assert cohen_kappa(ours, theirs) == pytest.approx(expected)
