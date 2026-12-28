"""Leaves a failing model alone for a while, so that customers do not wait for it one by one.

The circuit breaker pattern: https://learn.microsoft.com/en-us/azure/architecture/patterns/circuit-breaker
The router of LiteLLM has one too, but it gives up a stream after its first piece (decision 0019).
"""

import time
from collections.abc import Callable

# The example of LiteLLM: https://docs.litellm.ai/docs/proxy/reliability
FAILURES = 3  # one after another
ASIDE_S = 30


class Breaker:
    def __init__(self, trial_s: float, clock: Callable[[], float] = time.monotonic) -> None:
        """`trial_s`: how long the first words of the model may take."""
        self._trial_s: float = trial_s
        self._clock: Callable[[], float] = clock
        self._failures: int = 0
        self._aside_until: float = 0.0
        self._trying: bool = False

    def lets_through(self) -> bool:
        """After the pause one question tries the model, and the others keep passing it by until
        that one ends well. A trial without a result makes room for the next one in time."""
        if self._failures < FAILURES:
            return True
        if self._clock() < self._aside_until:
            return False
        self._aside_until = self._clock() + self._trial_s
        self._trying = True
        return True

    def failed(self) -> None:
        self._failures += 1
        self._trying = False
        self._aside_until = self._clock() + ASIDE_S

    def worked(self) -> None:
        """A reply that began before the failures says nothing about the model now."""
        if self._failures < FAILURES or self._trying:
            self._failures = 0
            self._trying = False
