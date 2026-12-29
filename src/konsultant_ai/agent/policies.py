"""The customers of the test database: `data/policies.toml`, all of them invented."""

import tomllib
from datetime import date
from pathlib import Path
from typing import ClassVar, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from konsultant_ai.corpus.build import ROOT

POLICIES = ROOT / "data" / "policies.toml"


class Policy(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    number: str = Field(pattern=r"^PL-\d{6}$")
    insurer: str
    covers: str
    car: str
    valid_from: date
    valid_to: date

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> Policy:
        if self.valid_to <= self.valid_from:
            raise ValueError("the policy ends before it starts")
        return self

    def covers_day(self, day: date) -> bool:
        return self.valid_from <= day <= self.valid_to


def load_policies(path: Path = POLICIES) -> list[Policy]:
    rows = cast(list[object], tomllib.loads(path.read_text(encoding="utf-8"))["policy"])
    return [Policy.model_validate(row) for row in rows]
