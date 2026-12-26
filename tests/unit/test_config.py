"""A probe deadline that never passes, or that hangs a readiness request, is refused at start."""

import pytest
from pydantic import ValidationError

from konsultant_ai.config import Settings


@pytest.mark.parametrize("seconds", [0, -1, 31])
def test_a_probe_deadline_outside_its_range_is_refused(seconds: float) -> None:
    with pytest.raises(ValidationError, match="probe_timeout_s"):
        Settings(probe_timeout_s=seconds)
