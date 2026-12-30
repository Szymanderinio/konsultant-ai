"""The answers that a person labels, and the labels. The judge of M6 is measured against them.

    uv run python -m konsultant_ai.evaluation.labels   # draws eval/answers-to-label.jsonl

The answers kept in `data/cache/answers/` are free; a missing one is asked for, and Claude is paid.
"""

import asyncio
import random
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from konsultant_ai.answering.gateway import BIELIK
from konsultant_ai.answering.reply import Citation
from konsultant_ai.corpus.build import ROOT
from konsultant_ai.evaluation.compare_answers import (
    CLAUDE,
    EVERY,
    LOCAL,
    Question,
    Record,
    load_questions,
    run_model,
)

TO_LABEL = ROOT / "eval" / "answers-to-label.jsonl"
LABELS = ROOT / "eval" / "labels.jsonl"
SEED = 20261229
# (for the rubric and the choice of the judge, for the exam)
SHARES = {LOCAL: (9, 18), "Claude Haiku 5.5": (3, 6), "Claude Sonnet 5.6": (3, 6)}

type Part = Literal["tuning", "exam"]
type Drawn = tuple[str, Question, Record]  # the model, what it was asked, what it said


class ToLabel(BaseModel):
    """One answer as the customer reads it: the words, and under them each quote with its place. The
    variant is a part of the evidence: the same sentence can hold for one variant only."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^a\d{2}$")
    part: Part
    model: str
    question_id: str
    question: str
    citations: list[Citation] = Field(min_length=1)
    answer: str = Field(min_length=1)


class Label(BaseModel):
    """Does the answer say what its quotes say? The rule for "bad" is in docs/spec.md, M6."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^a\d{2}$")
    good: bool
    why: str = ""
    by: Literal[
        "the owner",
        "the owner, who saw the marks of ten Claude agents",
        "Claude, approved by the owner",
        "most of ten Claude agents, approved by the owner",
    ]


def draw(
    given: Mapping[str, Sequence[tuple[Question, Record]]],
    shares: Mapping[str, tuple[int, int]],
    seed: int,
) -> list[ToLabel]:
    """One answer to a question. The tuning part comes first; inside a part the models are mixed."""
    chance = random.Random(seed)  # noqa: S311 -- a draw that can be repeated, not a secret
    used: set[str] = set()
    parts: dict[Part, list[Drawn]] = {"tuning": [], "exam": []}
    for model, (tuning, exam) in shares.items():
        free = [
            (model, question, record)
            for question, record in given[model]
            if record.outcome == "answered" and question.item.id not in used
        ]
        if len(free) < tuning + exam:
            raise ValueError(f"{model}: {len(free)} answers, {tuning + exam} needed")
        drawn = chance.sample(free, tuning + exam)
        used |= {question.item.id for _, question, _ in drawn}
        parts["tuning"] += drawn[:tuning]
        parts["exam"] += drawn[tuning:]
    for part in parts.values():
        chance.shuffle(part)
    ordered: list[tuple[Part, Drawn]] = [
        (part, one) for part, drawn in parts.items() for one in drawn
    ]
    return [
        ToLabel(
            id=f"a{number:02}",
            part=part,
            model=model,
            question_id=question.item.id,
            question=question.item.question,
            citations=record.citations,
            answer=record.answer,
        )
        for number, (part, (model, question, record)) in enumerate(ordered, start=1)
    ]


def load_to_label(path: Path) -> list[ToLabel]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [ToLabel.model_validate_json(line) for line in lines]


def load_labels(path: Path) -> list[Label]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Label.model_validate_json(line) for line in lines]


async def main() -> None:
    if LABELS.exists():  # a label holds only the id of its answer
        raise SystemExit(f"{LABELS.name} exists: a new draw would give its labels to other answers")
    questions, sources = await load_questions()
    of_local = [q for number, q in enumerate(questions) if number % EVERY in (0, 1)]
    given = {LOCAL: await run_model(BIELIK, of_local, sources)}
    given |= {name: await run_model(model, questions, sources) for name, model in CLAUDE.items()}
    asked = {name: of_local if name == LOCAL else questions for name in given}
    pairs = {name: list(zip(asked[name], given[name], strict=True)) for name in given}
    drawn = draw(pairs, SHARES, SEED)
    TO_LABEL.write_text("".join(f"{one.model_dump_json()}\n" for one in drawn), encoding="utf-8")
    print(f"{len(drawn)} answers in {TO_LABEL.relative_to(ROOT)}")


if __name__ == "__main__":
    asyncio.run(main())
