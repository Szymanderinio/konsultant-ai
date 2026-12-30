"""The gate in CI: a changed prompt or model answers 20 questions, and code checks the replies.

    make gate           # ends with 1 when fewer replies are good than the limit; about 0.25 USD
    make gate DRAW=1    # draws the questions again, after the chunks or the search have changed

What it checks, and which breaks it must refuse: docs/spec.md, M6. The passages of a question are
kept as hashes in `eval/gate.jsonl` and cut again from the documents, so the texts of the insurers
stay out of the repo and CI needs neither the search nor its models.
"""

import argparse
import asyncio
import hashlib
import random
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from typing import ClassVar, cast

from pydantic import BaseModel, ConfigDict

from konsultant_ai.answering.gateway import ANSWERS_WITH, AnswerModel
from konsultant_ai.answering.prompt import Message, messages
from konsultant_ai.answering.reply import CheckedReply
from konsultant_ai.corpus.build import ROOT
from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation.compare import load_benchmark
from konsultant_ai.evaluation.compare_answers import (
    Kind,
    Question,
    Record,
    ask_model,
    is_good,
    kind_of,
    load_questions,
)
from konsultant_ai.evaluation.golden import GoldenItem
from konsultant_ai.retrieval.chunking import Chunk, chunks_to_index
from konsultant_ai.retrieval.models import token_counter

GATE = ROOT / "eval" / "gate.jsonl"
DRAWN: dict[Kind, int] = {"answerable": 14, "not found": 2, "unanswerable": 4}
SEED = 20261230
AT_ONCE = 4
TRIES = 2  # when a reply is too slow; one outage of a minute is not a bad prompt
LIMIT = 19  # the lowest of 10 runs of the prompt of 2026-12-30 (`experiments/gate_breaks.py`)

type Write = Callable[[str, Sequence[Chunk], Mapping[str, str]], list[Message]]


class Row(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str
    passages: list[str]


class MissingPassageError(Exception):
    """The documents are cut in another way now, so the gate would ask about something else."""


def hash_of(chunk: Chunk) -> str:
    text = "\n".join([chunk.document, chunk.variant, chunk.text])
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def draw(questions: Sequence[Question], seed: int = SEED) -> list[Row]:
    chance = random.Random(seed)  # noqa: S311 - a draw that can be repeated, not a secret
    rows: list[Row] = []
    for kind, count in DRAWN.items():
        of_kind = [question for question in questions if kind_of(question) == kind]
        rows += [
            Row(id=question.item.id, passages=[hash_of(chunk) for chunk in question.passages])
            for question in chance.sample(of_kind, count)
        ]
    return sorted(rows, key=lambda row: row.id)


def load_rows(file: Path = GATE) -> list[Row]:
    return [Row.model_validate_json(line) for line in file.read_text("utf-8").splitlines()]


def with_passages(
    rows: Sequence[Row], items: Sequence[GoldenItem], chunks: Sequence[Chunk]
) -> list[Question]:
    by_id = {item.id: item for item in items}
    by_hash = {hash_of(chunk): chunk for chunk in chunks}
    missing = sorted({one for row in rows for one in row.passages} - by_hash.keys())
    if missing:
        raise MissingPassageError(f"{len(missing)} passages are gone: run `make gate DRAW=1`")
    return [Question(by_id[row.id], [by_hash[one] for one in row.passages]) for row in rows]


def _numbers(text: str) -> set[str]:
    joined = re.sub(r"(?<=\d)[\s.\u00a0](?=\d{3}\b)", "", text)  # "1 000 000" is one number
    return set(re.findall(r"\d+(?:,\d+)?", joined))


def loose_numbers(question: Question, record: Record) -> set[str]:
    """Numbers of the answer that neither its quotes nor the question have."""
    shown = " ".join([question.item.question, *(citation.text for citation in record.citations)])
    return _numbers(record.answer) - _numbers(shown)


def is_passed(question: Question, record: Record) -> bool:
    """A reply that broke off is not good, even where "I do not find it" would be."""
    whole = record.outcome != "broken"
    return whole and is_good(question, record) and not loose_numbers(question, record)


async def replies(
    model: AnswerModel,
    questions: Sequence[Question],
    sources: Sequence[Source],
    write: Write = messages,
) -> list[Record]:
    """Asked anew every time: a kept reply says nothing about the prompt of today."""
    titles = {source.id: source.title for source in sources}
    by_id = {source.id: source for source in sources}
    turns = asyncio.Semaphore(AT_ONCE)

    async def one(question: Question) -> Record:
        sent = write(question.item.question, question.passages, titles)
        async with turns:
            for _ in range(TRIES):
                checked = CheckedReply(question.passages, by_id)
                with suppress(TimeoutError):
                    return await ask_model(model, question, sent, checked, request="gate")
        return Record(
            id=question.item.id, request="gate", outcome="broken", citations=[], answer="",
            checked_s=None, whole_s=0, usd=0, raw="",
        )  # fmt: skip

    return list(await asyncio.gather(*(one(question) for question in questions)))


def _shown(question: Question, record: Record) -> str:
    item, loose = question.item, sorted(loose_numbers(question, record))
    lines = [
        f"{item.id} ({kind_of(question)}, {record.outcome}) {item.question}",
        f"  right: {item.answer}",
        f"  given: {record.answer or 'nothing'}",
    ]
    return "\n".join([*lines, f"  numbers from nowhere: {', '.join(loose)}"] if loose else lines)


def refused(questions: Sequence[Question], records: Sequence[Record]) -> list[str]:
    pairs = zip(questions, records, strict=True)
    return [
        _shown(question, record) for question, record in pairs if not is_passed(question, record)
    ]


def load_gate() -> tuple[list[Question], list[Source]]:
    benchmark = load_benchmark()
    chunks = chunks_to_index(benchmark.documents, token_counter())
    return with_passages(load_rows(), benchmark.items, chunks), benchmark.sources


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Refuse a prompt or a model that answers worse.")
    parser.add_argument("--draw", action="store_true", help="draw the questions again")
    if cast(bool, parser.parse_args(argv).draw):
        rows = draw(asyncio.run(load_questions())[0])
        GATE.write_text("".join(row.model_dump_json() + "\n" for row in rows), encoding="utf-8")
        print(f"{len(rows)} questions in {GATE.relative_to(ROOT)}")
        return 0
    questions, sources = load_gate()
    given = asyncio.run(replies(ANSWERS_WITH, questions, sources))
    wrong = refused(questions, given)
    print(*wrong, sep="\n")
    good = len(questions) - len(wrong)
    usd = sum(one.usd for one in given)
    print(f"good: {good} of {len(questions)}, at least {LIMIT} needed, {usd:.2f} USD")
    return 0 if good >= LIMIT else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
