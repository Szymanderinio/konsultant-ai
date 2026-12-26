"""Every golden quote occurs on its page of the converted corpus. Needs `make corpus` first."""

import pytest

from konsultant_ai.corpus.build import CONVERTED
from konsultant_ai.evaluation.golden import GOLDEN, load_golden, quote_problems

pytestmark = pytest.mark.corpus


def test_every_quote_is_on_its_page() -> None:
    assert quote_problems(load_golden(GOLDEN), CONVERTED) == []
