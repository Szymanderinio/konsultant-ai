"""A model that keeps failing is left alone for a while, then tried with one question."""

import pytest

from konsultant_ai.answering.breaker import ASIDE_S, FAILURES, Breaker


class Clock:
    now: float = 100.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def broken(clock: Clock) -> Breaker:
    breaker = Breaker(trial_s=15, clock=clock)
    for _ in range(FAILURES):
        assert breaker.lets_through()
        breaker.failed()
    return breaker


def test_a_model_is_set_aside_after_failures_one_after_another(broken: Breaker) -> None:
    assert not broken.lets_through()


def test_a_reply_between_the_failures_starts_the_count_again(clock: Clock) -> None:
    breaker = Breaker(trial_s=15, clock=clock)
    for _ in range(3):
        for _ in range(FAILURES - 1):
            breaker.failed()
        breaker.worked()
    assert breaker.lets_through()


def test_after_the_pause_one_question_tries_the_model(clock: Clock, broken: Breaker) -> None:
    clock.now += ASIDE_S
    assert [broken.lets_through() for _ in range(3)] == [True, False, False]


def test_a_trial_that_works_brings_the_model_back(clock: Clock, broken: Breaker) -> None:
    clock.now += ASIDE_S
    assert broken.lets_through()
    broken.worked()
    assert [broken.lets_through() for _ in range(3)] == [True, True, True]


def test_a_reply_that_began_before_the_failures_does_not_bring_the_model_back(
    clock: Clock, broken: Breaker
) -> None:
    broken.worked()
    assert not broken.lets_through()
    clock.now += ASIDE_S
    assert [broken.lets_through() for _ in range(2)] == [True, False]


def test_a_trial_that_fails_sets_it_aside_again(clock: Clock, broken: Breaker) -> None:
    clock.now += ASIDE_S
    assert broken.lets_through()
    clock.now += 5
    broken.failed()
    clock.now += ASIDE_S - 1
    assert not broken.lets_through()
    clock.now += 1
    assert broken.lets_through()


def test_a_slow_model_gets_one_trial_at_a_time(clock: Clock) -> None:
    breaker = Breaker(trial_s=45, clock=clock)
    for _ in range(FAILURES):
        breaker.failed()
    clock.now += ASIDE_S
    assert breaker.lets_through()
    clock.now += 44  # its first words can still come
    assert not breaker.lets_through()
    clock.now += 1
    assert breaker.lets_through()


def test_a_trial_without_a_result_does_not_block_the_model(clock: Clock, broken: Breaker) -> None:
    clock.now += ASIDE_S
    assert broken.lets_through()  # the customer left in the middle
    clock.now += ASIDE_S
    assert broken.lets_through()
