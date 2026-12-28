"""Ranking metrics: did the search return the chunk with the answer, and how high?

`found` holds chunk ids, best result first. Only the first `k` results count: the model that writes
the answer sees no more than that.
"""

from math import comb, log2


def recall_at_k(found: list[str], good: set[str], k: int) -> float:
    """The share of the good chunks that is in the first k results; 0.0 when none is good."""
    if not good:
        return 0.0
    return len(good & set(found[:k])) / len(good)


def reciprocal_rank(found: list[str], good: set[str], k: int) -> float:
    """1 / place of the first good chunk; 0.0 when it is not in the first k results."""
    for place, chunk in enumerate(found[:k], start=1):
        if chunk in good:
            return 1 / place
    return 0.0


def dcg(points: list[int]) -> float:
    """Points of the results, each divided by log2(place + 1): the lower, the less it counts."""
    return sum(p / log2(place + 1) for place, p in enumerate(points, start=1))


def ndcg_at_k(found: list[str], grades: dict[str, int], k: int) -> float:
    """DCG of the first k results divided by the DCG of the best possible order.

    `grades` gives the points of each good chunk (2 = full answer, 1 = partial); 0.0 when no
    chunk has any.
    """
    if not any(grades.values()):
        return 0.0
    got = [grades.get(chunk, 0) for chunk in found[:k]]
    ideal = sorted(grades.values(), reverse=True)[:k]
    return dcg(got) / dcg(ideal)


def sign_test(only_a: int, only_b: int) -> float:
    """How often chance splits the questions that differ at least this unevenly (exact, two-sided).

    A question that both ways find, or neither, says nothing about which is better and is left out.
    """
    n = only_a + only_b
    tail = sum(comb(n, k) for k in range(min(only_a, only_b) + 1))
    return min(1.0, 2 * tail / (1 << n))
