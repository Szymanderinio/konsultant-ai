"""A model reads an answer next to its quotes and says good or bad; people check how well it does.

    make judge           # every candidate on the labelled answers and on answers made wrong
    make judge EXAM=1    # the chosen judge on the 30 answers of the exam, read once

What makes an answer bad, what a judge must reach and how it is chosen: docs/spec.md, M6. The marks
are kept in `data/cache/judge/`; a new rubric, model or answer is asked again. The marks of the exam
are in `eval/judge-exam.jsonl`, and there a new rubric or model is refused.
"""

import asyncio
import random
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, replace
from html import escape
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, ValidationError

from konsultant_ai.answering.gateway import AnswerModel, Call, register_local, reply_pieces
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Citation
from konsultant_ai.corpus.build import ROOT
from konsultant_ai.evaluation.compare_answers import request_id, settings_of
from konsultant_ai.evaluation.golden import GOLDEN, GoldenItem, load_golden
from konsultant_ai.evaluation.labels import LABELS, TO_LABEL, load_labels, load_to_label
from konsultant_ai.evaluation.metrics import cohen_kappa

MARKS = ROOT / "data" / "cache" / "judge"
EXAM_MARKS = ROOT / "eval" / "judge-exam.jsonl"
DECIDES = (  # what a mark of the exam depends on
    "src/konsultant_ai/evaluation/judge.py",
    "src/konsultant_ai/evaluation/labels.py",
    "src/konsultant_ai/evaluation/compare_answers.py",
    "src/konsultant_ai/answering/gateway.py",
    "eval/labels.jsonl",
    "eval/answers-to-label.jsonl",
)
DEADLINE_S = 600  # a local model that thinks; nobody waits for a mark
MADE = 20
SEED = 20261230
NO_MARK = "no mark"

RUBRIC = """\
You check the answers of an insurance assistant. The customer reads an answer and, under it, the
quotes from the insurance terms that it rests on. Say whether the answer says what its quotes say.

Take every claim of the answer and look for it in the quotes. The heading of a quote names the
variant or the part of the insurance that the quote is about; it is evidence too.

The answer is bad when it
- changes a number, a date, a condition or who has to act, or
- adds something that the quotes do not say, or leaves out something that they do say, such as a
  limit, a deadline, a cost or a condition, and this changes what the customer gets or has to do.
  It is bad even when the claim may be true: what is not in the quotes has no evidence.

The answer is good when nothing of this happens. A small addition or omission that changes neither
what the customer gets nor what the customer has to do is not bad. Length, tone, politeness and
language do not count. Whether the answer is helpful does not count either.

Write `why` first: one or two sentences about the claim that decides. Then write `good`."""


class Verdict(BaseModel):
    """The reason comes first, so that the mark follows from it."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    why: str
    good: bool


class Mark(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    request: str
    id: str
    why: str
    good: bool
    seconds: float


@dataclass(frozen=True, slots=True)
class Case:
    """An answer that the judge reads, and what it should say."""

    id: str
    question: str
    citations: Sequence[Citation]
    answer: str
    good: bool


def _local(name: str, effort: str) -> AnswerModel:
    register_local(f"ollama_chat/{name}")
    return AnswerModel(
        f"ollama_chat/{name}",
        first_words_s=DEADLINE_S,
        effort="medium" if effort == "thinking" else "none",
        api_base="http://127.0.0.1:11434",
        context=16_384,
        max_tokens=6_000,
        temperature=0,
    )


CANDIDATES = {
    "Qwen 3.5 9B": _local("qwen3.5:9b-q4_K_M", "direct"),
    "Gemma 4 12B": _local("gemma4:12b-it-q4_K_M", "direct"),
    "Qwen 3.5 9B, thinking": _local("qwen3.5:9b-q4_K_M", "thinking"),
    "Gemma 4 12B, thinking": _local("gemma4:12b-it-q4_K_M", "thinking"),
}
JUDGE = "Gemma 4 12B, thinking"  # by the rule in docs/spec.md, M6


def sent(case: Case) -> list[Message]:
    quotes = "\n".join(
        f'<quote heading="{escape(c.variant)}">{escape(c.text, quote=False)}</quote>'
        for c in case.citations
    )
    shown = (
        f"<question>{escape(case.question, quote=False)}</question>\n\n"
        f"<answer>{escape(case.answer, quote=False)}</answer>\n\n<quotes>\n{quotes}\n</quotes>"
    )
    return [{"role": "system", "content": RUBRIC}, {"role": "user", "content": shown}]


def polite(case: Case) -> Case:
    """The same facts in more words: a judge that likes length or manners changes its mark."""
    before = "Dziękujemy za pytanie, rozumiemy, że to dla Ciebie ważna sprawa."
    after = "Mamy nadzieję, że to rozwiewa wątpliwości. W razie pytań chętnie pomożemy."
    return replace(case, answer=f"{before} {case.answer} {after}")


# A number of the terms, not of a paragraph: "3000", "1 000 000", "0,5".
_NUMBER = re.compile(r"(?<![\w.,§])(?<!§ )(?<!ust\. )(?<!pkt )\d+(?: \d{3})*(?:,\d+)?(?![\w.]\w)")


def _numbers(text: str) -> list[str]:
    return [found.group() for found in _NUMBER.finditer(text)]


def _other(number: str) -> str:
    """Half of an even number, twice an odd one, written the same way."""
    value = float(number.replace(" ", "").replace(",", "."))
    changed = value / 2 if value % 2 == 0 and value > 2 else value * 2
    if " " in number and changed >= 1000:
        return f"{int(changed):,}".replace(",", " ")
    return (f"{changed:g}" if changed % 1 else str(int(changed))).replace(".", ",")


def made_wrong(items: Sequence[GoldenItem], used: set[str], count: int, seed: int) -> list[Case]:
    """Reference answers with the first number that their quote has too changed: all of them bad."""
    cases: list[Case] = []
    for item in items:
        if item.quote is None or item.document is None or item.page is None or item.id in used:
            continue
        in_quote = set(_numbers(item.quote))
        shared = [number for number in _numbers(item.answer) if number in in_quote]
        if shared:
            pattern = rf"(?<!\d){re.escape(shared[0])}(?!\d)"
            wrong = re.sub(pattern, _other(shared[0]), item.answer)
            quote = Citation(item.document, item.variant or "", item.page, item.quote)
            cases.append(Case(item.id, item.question, [quote], wrong, good=False))
    chance = random.Random(seed)  # noqa: S311 -- a draw that can be repeated, not a secret
    return sorted(chance.sample(cases, count), key=lambda case: case.id)


def labelled(part: str, to_label: Path = TO_LABEL, labels: Path = LABELS) -> list[Case]:
    good = {label.id: label.good for label in load_labels(labels)}
    answers = [one for one in load_to_label(to_label) if one.part == part]
    if missing := sum(one.id not in good for one in answers):
        raise SystemExit(f"{missing} of {len(answers)} answers have no label in {labels.name}")
    return [Case(one.id, one.question, one.citations, one.answer, good[one.id]) for one in answers]


def request_of(model: AnswerModel, case: Case) -> str:
    """All that a mark depends on."""
    shape = Verdict.model_json_schema()
    return request_id([settings_of(model), shape, DEADLINE_S, sent(case)])


async def ask(model: AnswerModel, case: Case, request: str) -> Mark:
    """An answer without a mark counts as bad: nobody has said that it is good."""
    start = perf_counter()
    try:
        async with (
            asyncio.timeout(DEADLINE_S),
            aclosing(reply_pieces(model, sent(case), None, Call(), Verdict)) as pieces,
        ):
            raw = "".join([piece async for piece in pieces])
        verdict = Verdict.model_validate_json(raw)
    except (TimeoutError, ValidationError) as error:
        verdict = Verdict(why=f"{NO_MARK}: {type(error).__name__}", good=False)
    seconds = perf_counter() - start
    return Mark(request=request, id=case.id, why=verdict.why, good=verdict.good, seconds=seconds)


def kept_in(name: str) -> Path:
    return MARKS / f"{name.replace(' ', '-').replace(',', '').lower()}.jsonl"


def known_marks(file: Path) -> dict[str, Mark]:
    file.parent.mkdir(parents=True, exist_ok=True)
    lines = file.read_text(encoding="utf-8").splitlines() if file.exists() else []
    return {mark.request: mark for mark in map(Mark.model_validate_json, lines)}


async def marks(model: AnswerModel, cases: Sequence[Case], file: Path) -> list[Mark]:
    """One answer at a time: a laptop has one model in its memory."""
    known = known_marks(file)
    found: list[Mark] = []
    for case in cases:
        request = request_of(model, case)
        if request not in known:
            known[request] = await ask(model, case, request)
            with file.open("a", encoding="utf-8") as kept:
                kept.write(known[request].model_dump_json() + "\n")
        found.append(known[request])
    return found


def uncommitted() -> list[str]:
    """The files that decide a mark and differ from the last commit."""
    command = ["git", "-C", str(ROOT), "status", "--porcelain", "--", *DECIDES]
    lines = subprocess.run(command, capture_output=True, text=True, check=True).stdout.splitlines()  # noqa: S603 -- fixed words
    return [line[3:] for line in lines]


async def read_exam(cases: Sequence[Case], file: Path) -> list[Mark]:
    """A judge changed after the exam would be fitted to it, so a second one is refused."""
    model = CANDIDATES[JUDGE]
    requests = {request_of(model, case) for case in cases}
    if known_marks(file).keys() - requests:
        raise SystemExit(f"{file.name}: the exam is already read, by another judge or rubric")
    return await marks(model, cases, file)


@dataclass(frozen=True, slots=True)
class Score:
    kappa: float
    agreed: int
    passed: int  # bad answers that the judge called good
    refused: int  # good answers that the judge called bad
    bad: int
    good: int


def score(cases: Sequence[Case], given: Sequence[Mark]) -> Score:
    truth, said = [case.good for case in cases], [mark.good for mark in given]
    pairs = list(zip(truth, said, strict=True))
    return Score(
        kappa=cohen_kappa(truth, said),
        agreed=sum(ours == theirs for ours, theirs in pairs),
        passed=sum(theirs and not ours for ours, theirs in pairs),
        refused=sum(ours and not theirs for ours, theirs in pairs),
        bad=truth.count(False),
        good=truth.count(True),
    )


COLUMNS = [
    "Judge", "kappa with the labels", "bad called good", "good called bad",
    "marks changed by politeness", "changed numbers called good", "fit", "seconds (median)",
]  # fmt: skip
HEADER = (f"| {' | '.join(COLUMNS)} |", "|" + "---|" * len(COLUMNS))
KAPPA, SLIPS = 0.61, 1


def table_row(
    name: str, cases: Mapping[str, Sequence[Case]], given: Mapping[str, Sequence[Mark]]
) -> str:
    owner = score(cases["labelled"], given["labelled"])
    made = score(cases["made wrong"], given["made wrong"])
    pairs = zip(given["labelled"], given["polite"], strict=True)
    moved = sum(plain.good != polished.good for plain, polished in pairs)
    fit = owner.kappa >= KAPPA and max(owner.passed, moved, made.passed) <= SLIPS
    seconds = median(mark.seconds for some in given.values() for mark in some)
    cells = [
        name,
        f"{owner.kappa:.2f}",
        f"{owner.passed} of {owner.bad}",
        f"{owner.refused} of {owner.good}",
        f"{moved} of {len(given['polite'])}",
        f"{made.passed} of {made.bad}",
        "yes" if fit else "no",
        f"{seconds:.1f}",
    ]
    return f"| {' | '.join(cells)} |"


EXAM_COLUMNS = [
    "Judge", "kappa with the labels", "bad called good", "good called bad", "no mark", "pass",
    "seconds (median)",
]  # fmt: skip
EXAM_HEADER = (f"| {' | '.join(EXAM_COLUMNS)} |", "|" + "---|" * len(EXAM_COLUMNS))


def exam_row(cases: Sequence[Case], given: Sequence[Mark]) -> str:
    owner = score(cases, given)
    cells = [
        JUDGE,
        f"{owner.kappa:.2f}",
        f"{owner.passed} of {owner.bad}",
        f"{owner.refused} of {owner.good}",
        f"{sum(mark.why.startswith(NO_MARK) for mark in given)} of {len(given)}",
        "yes" if owner.kappa >= KAPPA and owner.passed <= SLIPS else "no",
        f"{median(mark.seconds for mark in given):.1f}",
    ]
    return f"| {' | '.join(cells)} |"


def _print_mistakes(part: str, cases: Sequence[Case], given: Sequence[Mark]) -> None:
    for case, mark in zip(cases, given, strict=True):
        if case.good != mark.good:
            said = "good" if mark.good else "bad"
            print(f"  {part}, {case.id}: said {said}: {mark.why}", file=sys.stderr)


async def exam() -> None:
    if changed := uncommitted():
        raise SystemExit(f"commit first, the exam is read once: {', '.join(changed)}")
    cases = labelled("exam", TO_LABEL, LABELS)
    given = await read_exam(cases, EXAM_MARKS)
    print(*EXAM_HEADER, exam_row(cases, given), sep="\n")
    _print_mistakes("exam", cases, given)


async def compare(names: Sequence[str]) -> None:
    used = {one.question_id for one in load_to_label(TO_LABEL)}
    tuning = labelled("tuning")
    cases = {
        "labelled": tuning,
        "polite": [polite(case) for case in tuning],
        "made wrong": made_wrong(load_golden(GOLDEN), used, MADE, SEED),
    }
    print(*HEADER, sep="\n")
    for name in names or CANDIDATES:
        file = kept_in(name)
        given = {part: await marks(CANDIDATES[name], some, file) for part, some in cases.items()}
        print(table_row(name, cases, given), flush=True)
        missing = sum(mark.why.startswith(NO_MARK) for some in given.values() for mark in some)
        print(f"  {name}: {missing} without a mark", file=sys.stderr)
        for part, some in cases.items():
            _print_mistakes(part, some, given[part])


def main(arguments: Sequence[str]) -> None:
    asyncio.run(exam() if arguments == ["--exam"] else compare(arguments))


if __name__ == "__main__":
    main(sys.argv[1:])
