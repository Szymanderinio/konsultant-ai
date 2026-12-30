"""The scripted conversations: what the customer says and what the agent has to do (M5).

`eval/scenarios.jsonl` scores the agent; `eval/scenarios-tuning.jsonl` is for writing its prompt.
"""

from datetime import date
from pathlib import Path
from typing import ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from konsultant_ai.corpus.build import ROOT

SCENARIOS = ROOT / "eval" / "scenarios.jsonl"
TUNING = ROOT / "eval" / "scenarios-tuning.jsonl"
TODAY = date(2026, 12, 29)  # "yesterday" in a script is the day before

type Tool = Literal["search_terms", "check_policy", "open_claim", "hand_off"]


class Button(BaseModel):
    """The customer presses a button under the data of a claim instead of writing."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    button: Literal["yes", "no"]


class Scenario(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[sth]\d{2}$")
    kind: str
    insurer: str
    language: Literal["pl", "en"]
    turns: list[str | Button] = Field(min_length=1)
    tools: list[Tool]  # each of them at least once
    never: list[Tool]
    quoted_turns: list[int]  # the messages about the terms: each gets an answer with a quote
    offer_turn: int | None  # counted from 1; None: the consultant must not be offered
    hand_off_turn: int | None
    claims: list[tuple[str, date]]  # all claims at the end: the policy and the day of the event
    policies_down: bool  # the policy system does not answer

    @model_validator(mode="after")
    def _can_be_met(self) -> Self:
        if set(self.tools) & set(self.never):
            raise ValueError("a tool is both required and forbidden")
        for turn in (*self.quoted_turns, self.offer_turn, self.hand_off_turn):
            if turn is not None and not 1 <= turn <= len(self.turns):
                raise ValueError(f"there is no turn {turn}")
        if self.hand_off_turn is not None and self.hand_off_turn != len(self.turns):
            raise ValueError("nobody answers after the hand-off, so it is the last turn")
        return self


def load_scenarios(path: Path) -> list[Scenario]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Scenario.model_validate_json(line) for line in lines]
