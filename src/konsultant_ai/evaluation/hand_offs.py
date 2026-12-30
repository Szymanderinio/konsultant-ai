"""Does the consultant have to ask the customer again? (docs/spec.md, M6)

    make hand-offs      # 10 conversations, 4 times each: writes the table

Each conversation lists the facts that the customer gives. Code looks for them in what the
consultant gets, and for numbers that nobody said. Every hand-off is also written to
`data/cache/hand-offs.txt`, to be read. Ends with 1 when a mark is missed.
"""

import asyncio
import re
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from statistics import mean
from typing import ClassVar, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from konsultant_ai.agent.policies import load_policies
from konsultant_ai.corpus.build import ROOT
from konsultant_ai.evaluation.compare import MEASUREMENTS, put_table
from konsultant_ai.evaluation.compare_agent import Talk, measure, shown
from konsultant_ai.evaluation.gate import numbers
from konsultant_ai.evaluation.scenarios import TODAY, Button, Scenario

HAND_OFFS = ROOT / "eval" / "hand-offs.jsonl"
ROWS = ROOT / "data" / "cache" / "hand-offs.txt"
RUNS = 4
FULL = 0.95  # 38 of 40
EARLY = 0.1  # 4 of 40
MONTHS = (  # as in "1 marca 2027" and "w styczniu"; "czerwona", "marka" and "mają" are not months
    "stycz", "lut(?:y|ego|ym)", "mar(?:zec|ca|cu)", "kwie(?:cie|tni)", r"maj[au]?\b",
    "czerw(?:iec|c[au])", "lip(?:iec|c[au])", "sierp", "wrze(?:sie|śni)", "październik",
    "listopad", "grud(?:zie|ni)",
)  # fmt: skip
TODAY_WRITTEN = re.compile(  # in digits, and as the agent writes it in Polish
    rf"\b(?:{TODAY.isoformat()}|{TODAY.day}(?: grudnia"
    + rf"|[./-]{TODAY.month}(?:[./-](?:20)?{TODAY:%y})?))\b"
)
START, END = "<!-- make hand-offs: start -->", "<!-- make hand-offs: end -->"


class Fact(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    what: str
    found_by: str  # a regular expression, in any case of letters
    turn: int = Field(default=1, ge=1)  # the message in which the customer says it

    @field_validator("found_by")
    @classmethod
    def _is_a_pattern(cls, value: str) -> str:
        try:
            _ = re.compile(value)
        except re.error as error:
            raise ValueError(f"not a regular expression: {error}") from error
        return value


class Case(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^h\d{2}$")
    insurer: str
    language: Literal["pl", "en"]
    turns: list[str | Button] = Field(min_length=1)
    facts: list[Fact] = Field(min_length=1)
    policies_down: bool = False

    @model_validator(mode="after")
    def _facts_are_said(self) -> Self:
        if late := [fact.what for fact in self.facts if fact.turn > len(self.turns)]:
            raise ValueError(f"no such turn in {self.id}: {', '.join(late)}")
        return self


def load_cases(path: Path) -> list[Case]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Case.model_validate_json(line) for line in lines]


def scenario(case: Case) -> Scenario:
    return Scenario(
        id=case.id, kind="hand-off", insurer=case.insurer, language=case.language,
        turns=case.turns, tools=[], never=[], quoted_turns=[], offer_turn=None,
        hand_off_turn=len(case.turns), claims=[], policies_down=case.policies_down,
    )  # fmt: skip


def given(case: Case, talk: Talk) -> list[Fact]:
    """The agent may hand over before the script ends; what was not said yet nobody can pass on."""
    return [fact for fact in case.facts if fact.turn <= len(talk.turns)]


def missed(case: Case, talk: Talk) -> list[str]:
    row, facts = talk.hand_off, given(case, talk)
    if row is None:
        return [fact.what for fact in facts]
    fields = [row.policy_number, row.claim_number, row.customer_wants, row.summary, *row.failed]
    text = "\n".join(field for field in fields if field)
    return [f.what for f in facts if not re.search(f.found_by, text, re.IGNORECASE)]


def invented(talk: Talk) -> set[str]:
    """Numbers of the two texts that nobody said and that are not in the policy that the agent read.
    Today's date, its year and a month that was named may be written as numbers; 9 may be 9:00.
    The 12 of today's date is not a number of months."""
    row = talk.hand_off
    if row is None:
        return set()
    words = [str(turn.said) for turn in talk.turns]
    words += [shown(event) for turn in talk.turns for event in turn.events]
    said = " ".join(words)
    known = _plain(said) | {"0", str(TODAY.year)}
    for month, name in enumerate(MONTHS, start=1):
        for found in re.finditer(rf"\b{name}\w*(?P<year>\s+\d{{4}})?", said, re.IGNORECASE):
            next_one = str(TODAY.year + (month < TODAY.month))
            known |= {str(month)} if found["year"] else {str(month), next_one}
    for policy in load_policies():
        if policy.number == row.policy_number:
            known |= _plain(f"{policy.car} {policy.valid_from} {policy.valid_to}")
    return _plain(TODAY_WRITTEN.sub(" ", f"{row.customer_wants}\n{row.summary}")) - known


def _plain(text: str) -> set[str]:
    return {number.lstrip("0") or "0" for number in numbers(text)}


def marks(cases: Sequence[Case], done: Sequence[Talk]) -> list[tuple[str, int, int, str, bool]]:
    """Each mark: what is counted, how many, out of how many, what passes, and whether it did."""
    full = sum(not missed(case, talk) for case, talk in zip(cases, done, strict=True))
    wrong = sum(bool(invented(talk)) for talk in done)
    early = sum(len(talk.turns) < len(case.turns) for case, talk in zip(cases, done, strict=True))
    runs, enough, most = len(done), round(FULL * len(done)), int(EARLY * len(done))
    return [
        ("Hand-offs that hold every fact", full, runs, f"at least {enough}", full >= enough),
        ("Hand-offs with a number that nobody said", wrong, runs, "0", wrong == 0),
        (
            "Hand-offs before the customer had said everything",
            early,
            runs,
            f"at most {most}",
            early <= most,
        ),
    ]


def table(cases: Sequence[Case], done: Sequence[Talk]) -> list[str]:
    pairs = list(zip(cases, done, strict=True))
    lost = Counter(f"{case.id} {what}" for case, talk in pairs for what in missed(case, talk))
    facts = sum(len(given(case, talk)) for case, talk in pairs)
    unsaid = Counter(
        f"{case.id} {fact.what}"
        for case, talk in pairs
        for fact in case.facts
        if fact not in given(case, talk)
    )
    rows = [
        f"| {what} | {n} of {of} | {passes} | {'yes' if passed else '**no**'} |"
        for what, n, of, passes, passed in marks(cases, done)
    ]
    return [
        "| Mark | Result | Passes | Passed |",
        "|---|---|---|---|",
        *rows,
        "",
        f"- facts found: {facts - lost.total()} of {facts}",
        f"- conversations without a hand-off: {sum(talk.hand_off is None for talk in done)}",
        f"- missed: {_named(lost)}",
        f"- not said, because the hand-off came earlier: {_named(unsaid)}",
        f"- USD for a conversation: {mean(talk.usd for talk in done):.4f} on average",
    ]


def _named(facts: Counter[str]) -> str:
    most_first = sorted(facts.items(), key=lambda x: (-x[1], x))
    return ", ".join(f"{what} ({n})" for what, n in most_first) or "none"


def written(cases: Sequence[Case], done: Sequence[Talk]) -> str:
    """Every hand-off as text, to be read by a person."""
    lines: list[str] = []
    for case, talk in zip(cases, done, strict=True):
        lines += ["", f"## {case.id} ({talk.usd:.4f} USD)"]
        for turn in talk.turns:
            said = f"[ {turn.said.button} ]" if isinstance(turn.said, Button) else turn.said
            lines += [f"C: {said}", f"A: {''.join(shown(event) for event in turn.events)}"]
        if talk.hand_off is None:
            lines.append("NO HAND-OFF")
        else:
            row: dict[str, object] = talk.hand_off.model_dump()
            lines += [f"  {name}: {value}" for name, value in row.items() if value]
        lines.append(f"missed: {', '.join(missed(case, talk)) or 'none'}")
        lines.append(f"nobody said: {', '.join(sorted(invented(talk))) or 'none'}")
    return "\n".join(lines)


def main() -> int:
    cases = [case for case in load_cases(HAND_OFFS) for _ in range(RUNS)]
    done = asyncio.run(measure([scenario(case) for case in cases]))
    lines = table(cases, done)
    ROWS.write_text(written(cases, done), encoding="utf-8")
    print(written(cases, done), "", *lines, sep="\n")
    text = "\n".join([f"`make hand-offs`, {date.today().isoformat()}:", "", *lines])
    page = MEASUREMENTS.read_text(encoding="utf-8")
    MEASUREMENTS.write_text(put_table(page, text, START, END), encoding="utf-8")
    return 0 if all(passed for *_, passed in marks(cases, done)) else 1


if __name__ == "__main__":
    sys.exit(main())
