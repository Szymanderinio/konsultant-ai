"""The marks of `make hand-offs`, on hand-offs written by hand."""

import re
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
    turns = [Turn(said, [*events], 0.5, 1.0) for said in case.turns]
    turns[-1].events.append(HandedOff("customer_asked"))
    return Talk(scenario(case), turns, [], ["hand_off"], 0.02, 1, 2000, hand_off=row)


def test_a_fact_is_found_in_the_fields_and_in_the_words() -> None:
    assert missed(CASE, talk()) == []
    no_fields = ROW.model_copy(update={"policy_number": None, "failed": []})
    assert missed(CASE, talk(no_fields)) == ["the policy", "policies down"]
    assert missed(CASE, talk(ROW.model_copy(update={"customer_wants": ""}))) == ["a tow truck"]


LATE = CASE.model_copy(
    update={
        "turns": [*CASE.turns, "Niech dzwoni przed 14."],
        "facts": [*CASE.facts, Fact(what="call before 14", found_by=r"\b14\b", turn=2)],
    }
)


def test_a_fact_counts_only_when_the_customer_had_the_time_to_say_it() -> None:
    whole = talk(case=LATE)
    early = replace(whole, turns=whole.turns[:1])
    assert missed(LATE, whole) == ["call before 14"]
    assert missed(LATE, early) == []
    lines = table([LATE, LATE], [whole, early])
    assert "- facts found: 6 of 7" in lines
    assert "- not said, because the hand-off came earlier: h01 call before 14 (1)" in lines
    assert (
        "| Hand-offs before the customer had said everything | 1 of 2 | at most 0 | **no** |"
        in lines
    )


def test_the_agent_talks_with_the_customer_of_the_case() -> None:
    case = LATE.model_copy(update={"insurer": "UNIQA", "language": "en", "policies_down": True})
    one = scenario(case)
    assert (one.insurer, one.language, one.policies_down) == ("UNIQA", "en", True)
    assert (one.turns, one.hand_off_turn) == (case.turns, 2)


def test_the_number_of_a_claim_is_a_field_that_holds_a_fact() -> None:
    case = CASE.model_copy(update={"facts": [Fact(what="the claim", found_by=r"SZK-\d+")]})
    assert missed(case, talk(case=case)) == ["the claim"]
    assert missed(case, talk(ROW.model_copy(update={"claim_number": "SZK-7"}), case)) == []


def test_the_price_is_that_of_one_conversation() -> None:
    done = [replace(talk(), usd=usd) for usd in (0.01, 0.03)]
    assert "- USD for a conversation: 0.0200 on average" in table([CASE, CASE], done)


def test_a_fact_of_a_turn_that_is_not_there_is_refused() -> None:
    facts = [{"what": "x", "found_by": "x", "turn": 2}]
    with pytest.raises(ValueError, match="turn"):
        _ = Case.model_validate({**CASE.model_dump(), "facts": facts})


def test_a_conversation_without_a_hand_off_holds_no_fact() -> None:
    assert missed(CASE, talk(None)) == ["the policy", "a tow truck", "policies down"]
    assert invented(talk(None)) == set()


@pytest.mark.parametrize(
    ("summary", "wrong"),
    [
        ("Od 9:00, 1200 zł, 1 200 zł.", set[str]()),
        ("Dziś, 29.12.2026, 29.12, 2026-12-29, 29 grudnia 2026.", set[str]()),
        ("Prawo jazdy od 12 miesięcy, 29 lat.", {"12", "29"}),
        ("Czeka 3 godziny.", {"3"}),
        ("Polisa PL-450267.", {"450267"}),
        ("Agent podał 7 dni.", set[str]()),
    ],
)
def test_a_number_that_nobody_said_is_found(summary: str, wrong: set[str]) -> None:
    row = ROW.model_copy(update={"summary": summary})
    assert invented(talk(row, CASE, Said("Masz 07 dni."))) == wrong
    assert invented(talk(ROW.model_copy(update={"customer_wants": summary}))) >= wrong


@pytest.mark.parametrize(
    "today",
    ["29.12.2026", "29.12.26", "29/12/2026", "29-12-2026", "29 grudnia 2026", "w 2026 roku"],
)
def test_the_date_of_today_is_known_in_every_form(today: str) -> None:
    row = ROW.model_copy(update={"summary": f"Zgłoszono {today}.", "policy_number": None})
    assert invented(talk(row)) == set()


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
        "at most 4",
    ]
    assert passed(38, 0) == [True, True, True]
    assert passed(37, 0) == [False, True, True]
    assert passed(40, 1) == [True, False, True]


@pytest.mark.parametrize(("early", "is_passed"), [(4, True), (5, False)])
def test_an_agent_that_hands_over_before_the_facts_does_not_pass(
    early: int, is_passed: bool
) -> None:
    whole = talk(ROW.model_copy(update={"summary": "Od 9:00, 1200 zł, przed 14."}), LATE)
    first = replace(talk(case=LATE), turns=whole.turns[:1])
    done = [first] * early + [whole] * (40 - early)
    assert [is_so for *_, is_so in marks([LATE] * 40, done)] == [True, True, is_passed]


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


def test_a_number_of_the_customer_is_not_found_inside_a_longer_one() -> None:
    facts = [(case, fact) for case in load_cases(HAND_OFFS) for fact in case.facts]
    said = [
        (fact, re.search(fact.found_by, str(turn), re.IGNORECASE))
        for case, fact in facts
        for turn in case.turns
    ]
    digits = [(fact, found[0]) for fact, found in said if found and found[0][:1].isdigit()]
    assert len(digits) >= 5
    assert [fact.what for fact, text in digits if re.search(fact.found_by, f"1{text}")] == []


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
            for fact in case.facts:
                asked = re.compile(fact.found_by, re.IGNORECASE)
                heard = [n for n, x in enumerate(case.turns, 1) if asked.search(str(x))]
                assert fact.what in from_code or fact.turn == heard[0], (case.id, fact.what)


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
