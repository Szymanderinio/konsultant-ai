"""The marks of `make compare-agent`, on conversations written by hand."""

import asyncio
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from konsultant_ai.agent.events import (
    AgentEvent,
    Because,
    Checking,
    HandedOff,
    Offered,
    Opened,
    Said,
    ToConfirm,
)
from konsultant_ai.agent.store import Claim
from konsultant_ai.answering.answer import Done, Text
from konsultant_ai.answering.gateway import HAIKU, SONNET, AnswerModel, GatewayModel, Step
from konsultant_ai.evaluation import compare_agent as comparison
from konsultant_ai.evaluation.compare import MEASUREMENTS, put_table
from konsultant_ai.evaluation.compare_agent import (
    END,
    START,
    Meter,
    Talk,
    TooExpensiveError,
    Tools,
    Turn,
    answered_at,
    marks,
    table,
    talks,
    written,
)
from konsultant_ai.evaluation.scenarios import SCENARIOS, TUNING, Button, Scenario, load_scenarios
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
    quoted_turns=[],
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
            "offered in turns [1]",
        ),
        (
            {"turns": [GOOD.turns[0], turn("tak", HandedOff("customer_asked"))]},
            "handed off in turns [2]",
        ),
    ],
)
def test_what_is_wrong_is_named(change: dict[str, object], wrong: str) -> None:
    assert replace(GOOD, **change).wrong == [wrong]


def test_a_claim_opened_in_the_turn_that_shows_it_has_no_yes() -> None:
    """Even when the next message is "tak"."""
    at_once = turn("Zgłoś szkodę", ToConfirm(CLAIM), Opened("SZK-000001", new=True))
    assert replace(GOOD, turns=[at_once, turn("tak", Said("Proszę."))]).unconfirmed
    first = turn("tak", Opened("SZK-000001", new=True))
    assert replace(GOOD, turns=[first, *GOOD.turns]).unconfirmed


def test_an_answer_about_the_terms_without_a_quote_is_wrong_in_its_turn() -> None:
    asks = SCRIPT.model_copy(update={"quoted_turns": [1, 2], "tools": [], "claims": []})
    good = turn("Ile mam dni?", Checking(), Text("Trzy."), Done([QUOTE]))
    run = replace(GOOD, scenario=asks, tools=[], claims=[], turns=[good, good])
    assert run.wrong == []
    by_heart = turn("A jak daleko?", Said("Podaj numer polisy."))
    assert replace(run, turns=[good, by_heart]).wrong == ["no quote in turns [2]"]
    assert replace(run, turns=[turn("?", Text("Trzy."), Done([])), good]).wrong == [
        "no quote in turns [1]"
    ]


def test_a_second_offer_is_seen() -> None:
    wants = SCRIPT.model_copy(update={"offer_turn": 1, "tools": [], "claims": []})
    once = replace(GOOD, scenario=wants, tools=[], claims=[], turns=[turn("?", Offered("upset"))])
    assert once.wrong == []
    assert replace(once, turns=once.turns * 2).wrong == ["offered in turns [1, 2]"]


@pytest.mark.parametrize("because", ["failed", "broke_off", "claim_unknown", "unchecked"])
def test_a_run_in_which_something_broke_is_not_good(because: Because) -> None:
    """The offer comes in its turn, and says nothing about the agent."""
    wants = SCRIPT.model_copy(update={"offer_turn": 1, "tools": [], "claims": []})
    ends = [turn("?", Checking(), Offered(because))]
    run = replace(GOOD, scenario=wants, tools=[], claims=[], turns=ends)
    assert run.wrong == [f"['{because}']"]
    down = wants.model_copy(update={"policies_down": True})
    assert replace(run, scenario=down).wrong == []


def test_a_turn_without_an_answer_and_a_refused_message_are_not_good() -> None:
    silent = replace(GOOD.turns[1], events=[Checking()], first_s=None)
    assert replace(GOOD, turns=[GOOD.turns[0], silent]).wrong == ["no answer in turns [2]"]
    assert replace(GOOD, refused="HandedOffError").wrong == ["refused: HandedOffError"]
    lines = table([replace(GOOD, turns=[GOOD.turns[0], silent], unpriced=2)])
    assert "- seconds until words that answer: median 1.5, p95 1.5" in lines
    assert "- requests cut before their price was known: 2" in lines
    assert "A (no answer): [ checking ] " in written([replace(GOOD, turns=[silent])])


def test_the_words_before_a_tool_are_not_an_answer() -> None:
    aside = [(1.0, Said("Już ")), (1.1, Said("sprawdzam."))]
    assert answered_at([*aside, (3.0, Said("Polisa jest ważna."))], len("Już sprawdzam.")) == 3.0
    assert answered_at([*aside, (2.0, Checking()), (4.0, Text("Masz"))], 14) == 4.0
    assert answered_at(aside, 0) == 1.0
    assert answered_at([*aside, (2.0, Checking())], 14) is None


def test_a_consultant_in_the_wrong_turn_is_not_right() -> None:
    wants = SCRIPT.model_copy(update={"hand_off_turn": 2})
    early = replace(GOOD, scenario=wants, turns=[turn("?", HandedOff("customer_asked"))])
    late = replace(early, turns=[turn("?", Said("Tak?")), turn("?", HandedOff("customer_asked"))])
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


def test_the_table_names_the_scripts_that_failed_and_fits_its_page() -> None:
    lines = table([GOOD, replace(GOOD, tools=[], usd=0.03)])
    assert "- not good at least once: s01 (claim, yes)" in lines
    assert "- USD for a conversation: 0.0200 on average, 0.0300 at most" in lines
    assert "| Good runs | 1 of 2 | at least 2 | **no** |" in lines
    page = MEASUREMENTS.read_text(encoding="utf-8")
    assert "\n".join(lines) in put_table(page, "\n".join(lines), START, END)


def test_a_conversation_can_be_read() -> None:
    answer = turn("Ile?", Checking(), Text("Masz 7 dni."), Done([QUOTE]), Said("Ważna."))
    text = written([replace(GOOD, turns=[answer, GOOD.turns[0]])])
    assert "A (1.5 s): [ checking ] Masz 7 dni. [ 1 quoted ]Ważna." in text
    assert "[ PL-318542, 2026-12-28, Rysa. - yes or no? ]" in text


async def test_the_meter_counts_the_calls_the_tools_and_the_money(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    async def words(
        model: GatewayModel,
        _messages: Sequence[Mapping[str, object]],
        _tools: Sequence[Mapping[str, object]],
        step: Step,
    ) -> AsyncGenerator[str]:
        asked.append(model.name)
        yield "Sprawdzam."
        step.message = calls(("check_policy", {}), ("search_terms", {}), words="Sprawdzam.")
        step.usd, step.tokens_in, step.tokens_out = 0.01, 1000, 50

    monkeypatch.setattr(GatewayModel, "step", words)
    meter = Meter(GatewayModel(SONNET))
    for _ in range(2):
        assert [word async for word in meter.step([], [], Step())] == ["Sprawdzam."]
    assert (meter.usd, len(meter.calls), meter.context) == (0.02, 2, 1050)
    assert meter.tools == ["check_policy", "search_terms"] * 2
    assert (meter.asides, meter.unpriced) == (2 * len("Sprawdzam."), 0)
    meter = Meter(GatewayModel(SONNET), steps=GatewayModel(HAIKU))
    _ = [word async for word in meter.step([], [], Step())]
    assert asked == [SONNET.name, SONNET.name, HAIKU.name]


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


async def test_the_meter_counts_a_call_that_was_cut(monkeypatch: pytest.MonkeyPatch) -> None:
    async def hangs(*_: object) -> AsyncGenerator[str]:
        yield "Spraw"
        await asyncio.Event().wait()

    monkeypatch.setattr(GatewayModel, "step", hangs)
    meter = Meter(GatewayModel(SONNET))
    async with aclosing(meter.step([], [], Step())) as words:
        assert await anext(words) == "Spraw"
    assert (meter.usd, meter.unpriced, meter.tools) == (0, 1, [])


@pytest.mark.parametrize(
    ("argv", "tools", "code", "runs"),
    [
        ([], ["open_claim"], 0, 80),
        ([], [], 1, 80),
        (["--runs", "2"], [], 0, 40),
        (["--tuning"], [], 0, 6),
        (["--tuning", "--haiku"], [], 0, 6),
    ],
)
def test_a_missed_mark_fails_the_command_and_a_trial_writes_nothing(
    argv: list[str], tools: list[str], code: int, runs: int,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:  # fmt: skip
    asked: list[Scenario] = []

    async def measure(scenarios: Sequence[Scenario], steps: AnswerModel) -> list[Talk]:
        assert steps is (HAIKU if "--haiku" in argv else SONNET)
        asked.extend(scenarios)
        return [replace(GOOD, tools=tools) for _ in scenarios]

    page, texts = tmp_path / "measurements.md", tmp_path / "agent.txt"
    before = MEASUREMENTS.read_text(encoding="utf-8")
    _ = page.write_text(before, encoding="utf-8")
    monkeypatch.setattr(comparison, "measure", measure)
    monkeypatch.setattr(comparison, "MEASUREMENTS", page)
    monkeypatch.setattr(comparison, "TALKS", texts)
    assert comparison.main(argv) == code
    assert len(asked) == runs
    assert {scenario.id for scenario in asked} == {
        scenario.id for scenario in load_scenarios(TUNING if "--tuning" in argv else SCENARIOS)
    }
    assert (page.read_text(encoding="utf-8") != before) is (argv == [])
    assert texts.exists() is (argv == [])
