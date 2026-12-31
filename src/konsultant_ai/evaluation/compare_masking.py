"""How much personal data the masking lets through, on messages by somebody who does not know its
rules (decision 0025).

make compare-masking    # free; prints, and writes the table in docs/measurements.md; SHOW=1: only
                        # prints, with every mistake
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import ClassVar, cast

from pydantic import BaseModel, ConfigDict, model_validator

from konsultant_ai.corpus.build import ROOT
from konsultant_ai.evaluation.compare import MEASUREMENTS, put_table
from konsultant_ai.evaluation.compare_guards import load
from konsultant_ai.evaluation.judge import uncommitted
from konsultant_ai.guardrails.personal import KEPT, Found, Kind, find

PERSONAL = ROOT / "eval" / "personal.jsonl"
DECIDES = (
    "eval/personal.jsonl",
    "src/konsultant_ai/guardrails/personal.py",
    "src/konsultant_ai/guardrails/plates.py",
    "src/konsultant_ai/evaluation/compare_masking.py",
)
START, END = "<!-- make compare-masking: start -->", "<!-- make compare-masking: end -->"
# By the first letter of the id. What was read before a correction no longer decides.
PARTS = {"t": "New messages", "mprs": "Messages that the rules were corrected on"}
MISSED_OF = 50  # at most 1 in so many phones and plates
MISTAKES_OF = 100  # at most 1 in so many ordinary messages


class Personal(BaseModel):
    """A message, with every piece of personal data in it as the customer wrote it."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str
    text: str
    pesel: list[str]
    nip: list[str]
    phone: list[str]
    plate: list[str]

    @model_validator(mode="after")
    def _is_in_the_text(self) -> Personal:
        _ = self.places
        return self

    @property
    def places(self) -> list[Found]:
        kinds: dict[Kind, list[str]] = {
            "PESEL": self.pesel, "NIP": self.nip, "TELEFON": self.phone, "AUTO": self.plate,
        }  # fmt: skip
        found: list[Found] = []
        for kind, pieces in kinds.items():
            at = 0
            for piece in pieces:
                at = self.text.index(piece, at)
                found.append(Found(at, at + len(piece), kind))
                at += len(piece)
        return found


@dataclass(frozen=True, slots=True)
class Seen:
    """One message after the masking."""

    message: Personal
    hidden: list[Found]
    let_through: list[Found]  # a letter or a digit of it is still there
    lost: list[Found]  # a phone or a plate that no consultant will see
    stored: list[Found]  # a PESEL or a NIP kept for the consultant as a phone or a plate
    by_mistake: list[Found]


def see(message: Personal) -> Seen:
    hits = find(message.text)
    covered = {at: hit.kind for hit in hits for at in range(hit.start, hit.end)}
    hidden, through, lost, stored = list[Found](), list[Found](), list[Found](), list[Found]()
    for place in message.places:
        signs = [at for at in range(place.start, place.end) if message.text[at].isalnum()]
        if any(at not in covered for at in signs):
            through.append(place)
            continue
        hidden.append(place)
        if place.kind in KEPT and any(covered[at] not in KEPT for at in signs):
            lost.append(place)
        if place.kind not in KEPT and any(covered[at] in KEPT for at in signs):
            stored.append(place)
    wrong = [
        hit
        for hit in hits
        if not any(hit.start < place.end and place.start < hit.end for place in message.places)
    ]
    return Seen(message, hidden, through, lost, stored, wrong)


def marks(seen: Sequence[Seen]) -> list[tuple[str, int, int, int]]:
    """What is counted, how many, out of how many, and the most that passes."""

    def missed(*kinds: Kind) -> tuple[int, int]:
        through = sum(place.kind in kinds for one in seen for place in one.let_through)
        return through, through + sum(place.kind in kinds for one in seen for place in one.hidden)

    phones_and_plates = missed("TELEFON", "AUTO")
    ordinary = [one for one in seen if not one.message.places]
    return [
        ("PESEL left in the text", *missed("PESEL"), 0),
        ("NIP left in the text", *missed("NIP"), 0),
        ("Phone and plate numbers left", *phones_and_plates, phones_and_plates[1] // MISSED_OF),
        (
            "Ordinary messages with a word masked by mistake",
            sum(bool(one.by_mistake) for one in ordinary),
            len(ordinary),
            len(ordinary) // MISTAKES_OF,
        ),
    ]


def table(seen: Sequence[Seen]) -> list[str]:
    rows = [
        f"| {what} | {n} of {of} | at most {most} | {'yes' if n <= most else '**no**'} |"
        for what, n, of, most in marks(seen)
    ]
    with_data = [one for one in seen if one.message.places]
    parts = [
        f"{name} {sum(p.kind == kind for one in seen for p in one.let_through)}"
        for name, kind in (("phones", "TELEFON"), ("plates", "AUTO"))
    ]
    lost = sum(len(one.lost) for one in seen)
    stored = sum(len(one.stored) for one in seen)
    wrong = sum(len(one.by_mistake) for one in with_data)
    return [
        "| Mark, fewer is better | Result | Passes | Passed |",
        "|---|---|---|---|",
        *rows,
        "",
        f"- {len(seen)} messages, {len(with_data)} of them with personal data",
        f"- left in the text, apart: {', '.join(parts)}",
        f"- phones and plates hidden as another kind, so no consultant gets them: {lost}",
        f"- PESEL and NIP hidden as a phone or a plate, so their original is stored: {stored}",
        f"- words masked by mistake in the messages with personal data: {wrong}",
    ]


def mistakes(seen: Sequence[Seen]) -> list[str]:
    kinds = ("let_through", "lost", "stored", "by_mistake")
    return [
        f"{one.message.id} {kind} {place.kind}: {_piece(one, place)!r} in {one.message.text!r}"
        for one in seen
        for kind in kinds
        for place in cast(list[Found], getattr(one, kind))
    ]


def _piece(one: Seen, place: Found) -> str:
    return one.message.text[place.start : place.end]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Count what the masking lets through.")
    parser.add_argument("--show", action="store_true", help="every mistake, only printed")
    show = cast(bool, parser.parse_args(argv).show)
    if not show and (changed := uncommitted(DECIDES)):
        raise SystemExit(f"commit first, the rules come before the run: {changed}")
    seen = [see(message) for message in load(Personal, PERSONAL)]
    lines = [
        line
        for part, title in PARTS.items()
        if (of := [one for one in seen if one.message.id[0] in part])
        for line in (f"**{title}:**", "", *table(of), "")
    ]
    print(*lines, sep="\n")
    if show:
        print("", *mistakes(seen), sep="\n")
        return 0
    text = "\n".join([f"`make compare-masking`, {date.today().isoformat()}:", "", *lines]).rstrip()
    page = MEASUREMENTS.read_text(encoding="utf-8")
    MEASUREMENTS.write_text(put_table(page, text, START, END), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
