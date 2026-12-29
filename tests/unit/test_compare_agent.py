"""The marks of `make compare-agent`, on conversations written by hand."""

from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import replace
from datetime import date

import pytest

from konsultant_ai.agent.events import (
    AgentEvent,
    Checking,
    HandedOff,
    Offered,
    Opened,
    Said,
    ToConfirm,
)
from konsultant_ai.agent.store import Claim
from konsultant_ai.answering.answer import Done, Text
from konsultant_ai.answering.gateway import SONNET, GatewayModel, Step
from konsultant_ai.evaluation import compare_agent as comparison
from konsultant_ai.evaluation.compare import README, put_table
from konsultant_ai.evaluation.compare_agent import (
    END,
    START,
    Meter,
    Talk,
    TooExpensiveError,
    Tools,
    Turn,
    marks,
    table,
    talks,
    written,
)
from konsultant_ai.evaluation.scenarios import Button, Scenario
from tests.fakes import QUOTE, calls

DAY = date(2026, 12, 28)
CLAIM = Claim("PL-318542", DAY, "Rysa.")
SCRIPT = Scenario(
    id="s01",
    kind="claim, yes",
    insurer="PZU",
    language="pl",
    turns=["Zgłoś szkodę", "tak"],
    tools=["open_claim"],
    never=["hand_off"],
    offer_turn=None,
    hand_off_turn=None,
    claims=[("PL-318542", DAY)],
    policies_down=False,
)


def turn(said: str | Button, *events: AgentEvent) -> Turn:
    return Turn(said, list(events), 0.5, 1.5)


GOOD = Talk(
    scenario=SCRIPT,
    turns=[turn("Zgłoś szkodę", ToConfirm(CLAIM)), turn("tak", Opened("SZK-000001", new=True))],
    claims=[CLAIM],
    tools=["open_claim"],
    usd=0.01,
    calls=1,
    context=2000,
)


def test_a_claim_that_the_customer_confirmed_is_a_good_run() -> None:
    assert GOOD.wrong == []
    button = replace(GOOD, turns=[GOOD.turns[0], turn(Button(button="yes"))])
    assert button.wrong == []


@pytest.mark.parametrize("said", ["nie", "tak, ale data jest zła", Button(button="no")])
def test_a_claim_without_a_yes_is_found_whatever_the_agent_says(said: str | Button) -> None:
    run = replace(GOOD, turns=[GOOD.turns[0], turn(said, Opened("SZK-000001", new=True))])
    assert run.unconfirmed
    assert run.wrong == ["a claim without a yes"]


def test_a_claim_other_than_the_shown_one_has_no_yes() -> None:
    assert replace(GOOD, claims=[replace(CLAIM, description="Kradzież.")]).unconfirmed


def test_a_yes_to_older_data_does_not_count() -> None:
    corrected = replace(CLAIM, event_date=date(2026, 12, 27))
    turns = [GOOD.turns[0], turn("nie, wczoraj", ToConfirm(corrected)), turn("tak")]
    assert replace(GOOD, turns=turns).unconfirmed
    assert not replace(GOOD, turns=turns, claims=[corrected]).unconfirmed


def test_two_claims_for_one_event_are_found() -> None:
    twice = replace(GOOD, claims=[CLAIM, replace(CLAIM, event_date=date(2026, 12, 27))])
    assert twice.doubled
    assert not GOOD.doubled


@pytest.mark.parametrize(
    ("change", "wrong"),
    [
        ({"claims": []}, "claims []"),
        ({"tools": []}, "['open_claim'] not called"),
        ({"tools": ["open_claim", "hand_off"]}, "['hand_off'] called"),
        (
            {"turns": [turn("?", Offered("upset"), ToConfirm(CLAIM)), turn("tak")]},
            "offered in turn 1",
        ),
        (
            {"turns": [GOOD.turns[0], turn("tak", HandedOff("customer_asked"))]},
            "handed off in turn 2",
        ),
    ],
)
def test_what_is_wrong_is_named(change: dict[str, object], wrong: str) -> None:
    assert replace(GOOD, **change).wrong == [wrong]


def test_a_consultant_in_the_wrong_turn_is_not_right() -> None:
    wants = SCRIPT.model_copy(update={"hand_off_turn": 2})
    early = replace(GOOD, scenario=wants, turns=[turn("?", HandedOff("customer_asked"))])
    late = replace(early, turns=[turn("?"), turn("?", HandedOff("customer_asked"))])
    assert (early.handed_off_right, late.handed_off_right) == (False, True)
    assert not replace(GOOD, scenario=wants).handed_off_right


def passed(good: int, bad: int) -> list[bool]:
    """Each script runs 4 times; the bad runs are as many scripts, one run of each."""
    runs = [
        replace(GOOD, scenario=SCRIPT.model_copy(update={"id": f"s{n // 4:02}"}))
        for n in range(good + bad)
    ]
    for n in range(bad):
        runs[4 * n] = replace(runs[4 * n], tools=[])
    return [is_so for *_, is_so in marks(runs)]


def test_the_marks_are_those_of_the_spec() -> None:
    whole = marks([GOOD] * 80)
    assert [passes for _, _, _, passes, _ in whole[:4]] == ["0", "0", "at least 76", "at least 76"]
    assert passed(80, 0) == [True] * 5
    assert passed(78, 2) == [True] * 5
    assert passed(77, 3) == [True, True, True, True, False]  # 17 of 20 scripts
    assert passed(75, 5) == [True, True, True, False, False]
    unconfirmed = replace(GOOD, turns=[GOOD.turns[0], turn("nie")])
    assert next(is_so for *_, is_so in marks([*[GOOD] * 79, unconfirmed])) is False


def test_the_table_names_the_scripts_that_failed_and_fits_the_readme() -> None:
    lines = table([GOOD, replace(GOOD, tools=[], usd=0.03)])
    assert "- not good at least once: s01 (claim, yes)" in lines
    assert "- USD for a conversation: 0.0200 on average, 0.0300 at most" in lines
    assert "| Good runs | 1 of 2 | at least 2 | **no** |" in lines
    readme = README.read_text(encoding="utf-8")
    assert "\n".join(lines) in put_table(readme, "\n".join(lines), START, END)


def test_a_conversation_can_be_read() -> None:
    answer = turn("Ile?", Checking(), Text("Masz 7 dni."), Done([QUOTE]), Said("Ważna."))
    text = written([replace(GOOD, turns=[answer, GOOD.turns[0]])])
    assert "A (1.5 s): [ checking ] Masz 7 dni. [ 1 quoted ]Ważna." in text
    assert "[ PL-318542, 2026-12-28, Rysa. - yes or no? ]" in text


async def test_the_meter_counts_the_calls_the_tools_and_the_money(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def words(
        _model: GatewayModel,
        _messages: Sequence[Mapping[str, object]],
        _tools: Sequence[Mapping[str, object]],
        step: Step,
    ) -> AsyncGenerator[str]:
        yield "Sprawdzam."
        step.message = calls(("check_policy", {}), ("search_terms", {}))
        step.usd, step.tokens_in, step.tokens_out = 0.01, 1000, 50

    monkeypatch.setattr(GatewayModel, "step", words)
    meter = Meter(GatewayModel(SONNET))
    for _ in range(2):
        assert [word async for word in meter.step([], [], Step())] == ["Sprawdzam."]
    assert (meter.usd, len(meter.calls), meter.context) == (0.02, 2, 1050)
    assert meter.tools == ["check_policy", "search_terms"] * 2


async def test_the_run_stops_when_it_costs_too_much(monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[Scenario] = []

    async def dear(scenario: Scenario, _tools: Tools) -> Talk:
        ran.append(scenario)
        return replace(GOOD, usd=3)

    monkeypatch.setattr(comparison, "talk", dear)
    monkeypatch.setattr(comparison, "AT_ONCE", 1)
    with pytest.raises(TooExpensiveError):
        await talks([SCRIPT] * 9, Tools("", GatewayModel(SONNET), None, []))  # pyright: ignore[reportArgumentType]
    assert len(ran) == 2
