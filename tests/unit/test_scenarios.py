"""The committed conversations can be run: they name policies and days that exist."""

import json

import pytest
from pydantic import ValidationError

from konsultant_ai.agent.policies import load_policies
from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import insurers, load_sources
from konsultant_ai.evaluation.scenarios import (
    SCENARIOS,
    TODAY,
    TUNING,
    Button,
    Scenario,
    load_scenarios,
)

SCORED, FOR_TUNING = load_scenarios(SCENARIOS), load_scenarios(TUNING)


def test_there_are_20_of_them_and_each_has_its_own_name() -> None:
    assert [scenario.id for scenario in SCORED] == [f"s{number:02}" for number in range(1, 21)]
    assert len({scenario.id for scenario in FOR_TUNING}) == len(FOR_TUNING)


def test_the_prompt_is_not_written_on_a_message_that_scores_it() -> None:
    def said(scenarios: list[Scenario]) -> set[str]:
        """Without the short ones, such as "tak"."""
        turns = (turn for scenario in scenarios for turn in scenario.turns)
        return {turn for turn in turns if isinstance(turn, str) and len(turn) > 15}

    assert said(SCORED) & said(FOR_TUNING) == set()


@pytest.mark.parametrize("scenario", [*SCORED, *FOR_TUNING], ids=lambda s: s.id)  # pyright: ignore[reportAny]
def test_an_expected_claim_is_one_that_can_be_opened(scenario: Scenario) -> None:
    policies = {policy.number: policy for policy in load_policies()}
    assert scenario.insurer in insurers(load_sources(SOURCES))
    for number, day in scenario.claims:
        assert policies[number].insurer == scenario.insurer
        assert policies[number].covers_day(day)
        assert day <= TODAY


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"never": ["check_policy"]}, "both required and forbidden"),
        ({"offer_turn": 2}, "there is no turn 2"),
        ({"quoted_turns": [1, 3]}, "there is no turn 3"),
        ({"turns": ["a", "b"], "hand_off_turn": 1}, "nobody answers after the hand-off"),
    ],
)
def test_a_scenario_that_nobody_can_pass_is_refused(change: dict[str, object], why: str) -> None:
    policy = next(scenario for scenario in SCORED if scenario.id == "s06")
    with pytest.raises(ValidationError, match=why):
        Scenario.model_validate_json(
            json.dumps({**policy.model_dump(mode="json"), "never": [], **change})
        )


def test_a_button_is_not_a_message() -> None:
    assert any(isinstance(turn, Button) for scenario in SCORED for turn in scenario.turns)
