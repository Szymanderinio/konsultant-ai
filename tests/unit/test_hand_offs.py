"""The marks of `make hand-offs`, on hand-offs written by hand."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import pytest

from konsultant_ai.agent.events import AgentEvent, HandedOff, Said
from konsultant_ai.agent.handoff import SUMMARY, WANTS, HandOff
from konsultant_ai.evaluation import hand_offs as module
from konsultant_ai.evaluation.compare import MEASUREMENTS, put_table
from konsultant_ai.evaluation.compare_agent import Talk, Turn
from konsultant_ai.evaluation.hand_offs import (
    END,
    HAND_OFFS,
    START,
    Case,
    Fact,
    invented,
    load_cases,
    marks,
    missed,
    scenario,
    table,
    written,
)
from konsultant_ai.evaluation.scenarios import SCENARIOS, TUNING, Scenario, load_scenarios

CASE = Case(
    id="h01",
    insurer="UNIQA",
    language="pl",
    turns=["Czekam na lawetę od 9 rano. Polisa PL-450266, 1 200 zł. Połącz mnie!"],
    facts=[
        Fact(what="the policy", found_by="PL-450266"),
        Fact(what="a tow truck", found_by="lawet"),
        Fact(what="policies down", found_by="check_policy"),
    ],
)
ROW = HandOff(
    reason="customer_asked",
    customer_wants="Czeka na Lawetę.",
    summary="Od 9:00, 1200 zł.",
    policy_number="PL-450266",
    tools=["check_policy"],
    failed=["check_policy"],
)


def talk(row: HandOff | None = ROW, case: Case = CASE, *events: AgentEvent) -> Talk:
    said = case.turns[-1]
    turn = Turn(said, [*events, HandedOff("customer_asked")], 0.5, 1.0)
    return Talk(scenario(case), [turn], [], ["hand_off"], 0.02, 1, 2000, hand_off=row)


def test_a_fact_is_found_in_the_fields_and_in_the_words() -> None:
    assert missed(CASE, talk()) == []
    no_fields = ROW.model_copy(update={"policy_number": None, "failed": []})
    assert missed(CASE, talk(no_fields)) == ["the policy", "policies down"]
    assert missed(CASE, talk(ROW.model_copy(update={"customer_wants": ""}))) == ["a tow truck"]


def test_a_conversation_without_a_hand_off_holds_no_fact() -> None:
    assert missed(CASE, talk(None)) == ["the policy", "a tow truck", "policies down"]
    assert invented(talk(None)) == set()


@pytest.mark.parametrize(
    ("summary", "wrong"),
    [
        ("Od 9:00, 1200 zł, 1 200 zł.", set[str]()),
        ("Dziś, 29.12.2026.", set[str]()),
        ("Czeka 3 godziny.", {"3"}),
        ("Polisa PL-450267.", {"450267"}),
        ("Agent podał 7 dni.", set[str]()),
    ],
)
def test_a_number_that_nobody_said_is_found(summary: str, wrong: set[str]) -> None:
    row = ROW.model_copy(update={"summary": summary})
    assert invented(talk(row, CASE, Said("Masz 07 dni."))) == wrong
    assert invented(talk(ROW.model_copy(update={"customer_wants": summary}))) >= wrong


def test_a_month_that_was_named_may_be_a_number_with_its_year() -> None:
    row = ROW.model_copy(update={"summary": "Od 01.2027.", "policy_number": None})
    january = CASE.model_copy(update={"turns": ["Od 9, 1200 zł, tylko na styczeń."]})
    assert invented(talk(row, january)) == set()
    assert invented(talk(row)) == {"1", "2027"}


@pytest.mark.parametrize(
    ("said", "summary", "wrong"),
    [
        ("Ważna od 1 marca 2025 do 28 lutego 2028.", "01.03.2025, 28.02.2028", set[str]()),
        ("Ważna od 1 marca 2025 do 28 lutego 2028.", "01.04.2025, 27.02.2028", {"4", "27"}),
        ("Do 9 sierpnia 2028.", "Do 09.08.2027.", {"2027"}),
        ("Czerwona mazda, mają nagranie.", "Szkoda z 06.05.", {"6", "5"}),
    ],
)
def test_a_date_in_words_may_be_written_in_numbers(
    said: str, summary: str, wrong: set[str]
) -> None:
    row = ROW.model_copy(update={"summary": summary, "policy_number": None})
    assert invented(talk(row, CASE, Said(said))) == wrong


def test_the_policy_that_was_read_is_a_source_too() -> None:
    """The agent does not have to tell the customer until when a policy is valid."""
    row = ROW.model_copy(update={"summary": "Volkswagen Passat 2020, ważna do 31.08.2027."})
    assert invented(talk(row)) == set()
    assert invented(talk(row.model_copy(update={"policy_number": None}))) == {
        "2020", "31", "8", "2027",
    }  # fmt: skip
    assert invented(talk(row.model_copy(update={"summary": "Ważna do 30.08.2027."}))) == {"30"}


def test_the_marks_are_those_of_the_spec() -> None:
    def passed(full: int, wrong_numbers: int) -> list[bool]:
        bad = talk(ROW.model_copy(update={"customer_wants": ""}))
        loose = talk(ROW.model_copy(update={"summary": "Od 9, 1200 zł, 77."}))
        good = [talk()] * (full - wrong_numbers)
        done = [*good, *[loose] * wrong_numbers, *[bad] * (40 - full)]
        return [is_so for *_, is_so in marks([CASE] * 40, done)]

    assert [passes for _, _, _, passes, _ in marks([CASE] * 40, [talk()] * 40)] == [
        "at least 38",
        "0",
    ]
    assert passed(38, 0) == [True, True]
    assert passed(37, 0) == [False, True]
    assert passed(40, 1) == [True, False]


def test_the_table_names_the_facts_that_were_missed() -> None:
    bad = talk(ROW.model_copy(update={"customer_wants": "", "summary": "77"}))
    lines = table([CASE, CASE, CASE], [talk(), bad, talk(None)])
    assert "| Hand-offs that hold every fact | 1 of 3 | at least 3 | **no** |" in lines
    assert "- facts found: 5 of 9" in lines
    assert "- conversations without a hand-off: 1" in lines
    assert "- missed: h01 a tow truck (2), h01 policies down (1), h01 the policy (1)" in lines
    page = MEASUREMENTS.read_text(encoding="utf-8")
    assert "\n".join(lines) in put_table(page, "\n".join(lines), START, END)


def test_every_hand_off_can_be_read_next_to_what_was_missed() -> None:
    bad = talk(ROW.model_copy(update={"customer_wants": "", "summary": "Od 77."}))
    text = written([CASE], [bad])
    assert "C: Czekam na lawetę" in text
    assert "summary: Od 77." in text
    assert "missed: a tow truck" in text
    assert "nobody said: 77" in text


def test_the_ten_conversations_are_new_and_their_customers_give_the_facts() -> None:
    cases = load_cases(HAND_OFFS)
    assert [case.id for case in cases] == [f"h{n:02}" for n in range(1, 11)]
    assert all(4 <= len(case.facts) <= 6 for case in cases)
    older = [*load_scenarios(SCENARIOS), *load_scenarios(TUNING)]
    assert not {str(one.turns[0]) for one in older} & {str(case.turns[0]) for case in cases}
    from_code = {"the policy system does not answer", "the claim that was just opened"}
    for case in cases:
        if case.language == "pl":  # the summary is in Polish, the words of an English customer not
            said = " ".join(str(turn) for turn in case.turns)
            row = ROW.model_copy(update={"policy_number": None, "failed": [], "summary": said})
            assert set(missed(case, talk(row, case))) <= from_code


def test_a_pattern_that_is_not_one_is_refused() -> None:
    with pytest.raises(ValueError, match="found_by"):
        _ = Fact(what="x", found_by="(")


@pytest.mark.parametrize(("row", "code"), [(ROW, 0), (None, 1)])
def test_each_conversation_runs_four_times_and_a_missed_mark_fails_the_command(
    row: HandOff | None, code: int, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    asked: list[Scenario] = []

    async def measure(scenarios: Sequence[Scenario]) -> list[Talk]:
        asked.extend(scenarios)
        return [replace(talk(row), scenario=one) for one in scenarios]

    def two(_: Path) -> list[Case]:
        return [CASE, CASE.model_copy(update={"id": "h02"})]

    page = tmp_path / "measurements.md"
    _ = page.write_text(MEASUREMENTS.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(module, "load_cases", two)
    monkeypatch.setattr(module, "measure", measure)
    monkeypatch.setattr(module, "MEASUREMENTS", page)
    monkeypatch.setattr(module, "ROWS", tmp_path / "hand-offs.txt")
    assert module.main() == code
    assert [one.id for one in asked] == ["h01"] * 4 + ["h02"] * 4
    assert asked[0].turns == CASE.turns
    assert "`make hand-offs`" in page.read_text(encoding="utf-8")
    assert "## h02" in (tmp_path / "hand-offs.txt").read_text(encoding="utf-8")


def test_the_two_texts_are_long_enough_for_the_facts() -> None:
    """The facts of the longest conversation fit in what the model may write."""
    longest = max(sum(len(fact.what) for fact in case.facts) for case in load_cases(HAND_OFFS))
    assert longest < WANTS + SUMMARY
