"""Unit tests see only the settings they pass: no shell variable, no `.env` in the working dir."""

from pathlib import Path

import pytest

from konsultant_ai.config import Settings


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.chdir(tmp_path)
