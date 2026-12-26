"""Settings: `.env` is read; a probe deadline that never passes or hangs a request is refused."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from konsultant_ai.config import Settings


@pytest.mark.parametrize("seconds", [0, -1, 31])
def test_a_probe_deadline_outside_its_range_is_refused(seconds: float) -> None:
    with pytest.raises(ValidationError, match="probe_timeout_s"):
        Settings(probe_timeout_s=seconds)


def test_settings_come_from_the_env_file_next_to_keys_of_other_tools(tmp_path: Path) -> None:
    # The unit tests run in tmp_path (conftest), so this is the `.env` the app would find.
    (tmp_path / ".env").write_text("QDRANT_URL=http://qdrant:6333\nHF_TOKEN=x\n")

    assert Settings().qdrant_url == "http://qdrant:6333"
