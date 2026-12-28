"""The model names the numbers of the sentences instead of copying them, measured (decision 0019).

    uv run --group embeddings --group lemmas python experiments/numbered.py

Copying takes most of the time before the first words: the quotes are longer than the answer. Here
every sentence of the passages has a number, the model writes numbers, and our code puts the text of
the terms in their place, the way the citations of the Claude API work inside. The same models,
effort, passages and marks as in `make compare-answers`; run that first. Spends about 0.10 USD for
Haiku.
"""

import argparse
import asyncio
import re
from collections.abc import Mapping, Sequence
from contextlib import aclosing
from html import escape
from itertools import pairwise
from statistics import median
from time import perf_counter
from typing import ClassVar, cast

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic_core import from_json

from konsultant_ai.answering.gateway import Call, reply_pieces
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Citation
from konsultant_ai.config import Settings
from konsultant_ai.evaluation.compare_answers import (
    DEADLINE_S,
    HAIKU,
    HEADER,
    MODELS,
    RECORDS,
    Outcome,
    Question,
    Record,
    answers,
    kept,
    load_questions,
    run_model,
    step_line,
    table_row,
)
from konsultant_ai.retrieval.chunking import Chunk

LONGEST = 40  # words; a list in the terms can go on for 250 words with commas only
SHORTEST = 4
_SHORT_FORMS = r"(?<!\b[Aa]rt)(?<!\bust)(?<!\bpkt)(?<!\bpoz)(?<!\bDz)(?<!\bnp)(?<!\bnr)(?<!\bS)"
_ITEM = r"(?:\d+[a-z]?[.)]|[a-z]\)|[\u2013-])\s"  # "1. ", "2a) ", "b) ", "- "
_END = re.compile(rf"{_SHORT_FORMS}\.\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ„(§]|{_ITEM})|;\s+|[:,]\s+(?={_ITEM})")
_COMMA = re.compile(r",\s+")


# The rules of `answering/prompt.py`, with `sentences` in the place of `quotes`.
SYSTEM = """\
You answer customers of a contact centre for motor insurance. You get passages from the insurance
terms and the law that apply to this customer, and the customer's question. Every sentence of the
passages has a number before it, in square brackets. A long sentence can have several numbers.

1. Put into `sentences` the numbers of the sentences that answer the question.
2. Then write `answer` for the customer, in the language of the question. Use only what those
sentences say. Write one to three short, full sentences in plain, everyday words. Speak to the
customer directly, as "you": tell them what to do, what they get and by when. Don't paste the
wording of the terms and don't mention passages or numbers of sentences.
3. If the passages don't answer the question, leave `sentences` and `answer` empty. Something that
the passages don't mention is not the same as something that the insurance doesn't cover, so never
conclude that from their silence. Don't use what you know from elsewhere. Do the same when the
passages contradict each other on what the customer asks.

A passage with a `variant` applies only to that variant of the insurance. When the customer names a
variant, use the passages of that variant and the ones without any."""


class Pointed(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    sentences: list[int]
    answer: str


def spans(text: str) -> list[tuple[int, int]]:
    """Where each sentence of the passage starts and ends. Together they are the whole passage."""
    return [
        part
        for whole in _joined(text, _cuts(text, _END, 0, len(text)), 0)
        for part in (
            [whole]
            if len(text[slice(*whole)].split()) <= LONGEST
            else _joined(text, _cuts(text, _COMMA, *whole), LONGEST)
        )
    ]


def _cuts(text: str, end: re.Pattern[str], start: int, stop: int) -> list[tuple[int, int]]:
    ends = [found.end() for found in end.finditer(text, start, stop)]
    return [(a, b) for a, b in pairwise([start, *ends, stop]) if a < b]


def _joined(text: str, parts: list[tuple[int, int]], room: int) -> list[tuple[int, int]]:
    """Neighbours together while they fit in `room` words; a very short part never stays alone."""
    joined: list[tuple[int, int]] = []
    for part in parts:
        if joined:
            before, both = joined[-1], (joined[-1][0], part[1])
            short = len(text[slice(*before)].split()) < SHORTEST
            if short or len(text[slice(*both)].split()) <= room:
                joined[-1] = both
                continue
        joined.append(part)
    return joined


def numbered(passages: Sequence[Chunk]) -> dict[int, tuple[Chunk, int, int]]:
    places = [(passage, *span) for passage in passages for span in spans(passage.text)]
    return dict(enumerate(places, start=1))


def messages(question: Question, titles: Mapping[str, str]) -> list[Message]:
    shown: list[str] = []
    places = numbered(question.passages)
    for passage in question.passages:
        variant = f' variant="{escape(passage.variant)}"' if passage.variant else ""
        shown.append(f'<passage document="{escape(titles[passage.document])}"{variant}>')
        shown += [f"[{n}] {p.text[a:b].strip()}" for n, (p, a, b) in places.items() if p is passage]
        shown.append("</passage>")
    listed = "\n".join(shown)
    content = f"<passages>\n{listed}\n</passages>\n\n<question>{question.item.question}</question>"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}]


def cited(numbers: Sequence[int], passages: Sequence[Chunk]) -> list[Citation] | None:
    """The text of the sentences, neighbours as one quote; None when a number does not exist."""
    places = numbered(passages)
    if any(number not in places for number in numbers):
        return None
    runs: list[tuple[Chunk, int, int]] = []
    for number in sorted(set(numbers)):
        passage, start, end = places[number]
        first = start
        if runs and runs[-1][0] is passage and runs[-1][2] == start:
            first = runs.pop()[1]
        runs.append((passage, first, end))
    return [
        Citation(p.document, p.variant, p.page_at(start), p.text[start:end].strip())
        for p, start, end in runs
    ]


async def ask(name: str, question: Question, titles: Mapping[str, str], request: str) -> Record:
    call, raw, checked_s, start = Call(), "", None, perf_counter()
    model, key = MODELS[name], Settings().anthropic_api_key
    pieces = reply_pieces(model, messages(question, titles), key, call, Pointed)
    async with asyncio.timeout(DEADLINE_S), aclosing(pieces) as stream:
        async for piece in stream:
            raw += piece
            read = cast(dict[str, object], from_json(raw, allow_partial="trailing-strings"))
            if checked_s is None and read.get("answer"):
                checked_s = perf_counter() - start
    whole_s = perf_counter() - start
    outcome: Outcome = "broken"
    citations: list[Citation] | None = None
    answer = ""
    try:
        reply = Pointed.model_validate_json(raw)
    except ValidationError:
        pass
    else:
        answer, citations = reply.answer, cited(reply.sentences, question.passages)
        if not reply.sentences:
            outcome = "not_in_terms"
        elif citations is None:
            outcome = "false_quote"
        elif answer.strip():
            outcome = "answered"
    return Record(
        id=question.item.id,
        request=request,
        outcome=outcome,
        citations=citations or [],
        answer=answer,
        checked_s=checked_s,
        whole_s=whole_s,
        usd=call.usd,
        raw=raw,
    )


def quoted_words(records: Sequence[Record]) -> float:
    answered = [record.citations for record in records if record.citations]
    return median(sum(len(c.text.split()) for c in citations) for citations in answered)


async def main(name: str) -> None:
    questions, titles = await load_questions()
    model = MODELS[name]

    def sent(question: Question) -> object:
        shown = messages(question, titles)
        return [model.name, model.effort, Pointed.model_json_schema(), shown]

    async def ask_kept(question: Question, request: str) -> Record:
        return await ask(name, question, titles, request)

    file = RECORDS / f"{model.name.split('/')[-1]}-{model.effort}-numbered.jsonl"
    pointed = await answers("numbers", questions, kept(file, sent, ask_kept))
    copied = await run_model(name, questions, titles)
    print(*HEADER, sep="\n")
    print(table_row(f"{name}: copied quotes", questions, copied))
    print(table_row(f"{name}: numbers of sentences", questions, pointed))
    print(step_line("numbers instead of copied quotes", questions, copied, pointed))
    print(f"words quoted, median: copied {quoted_words(copied)}, numbers {quoted_words(pointed)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=list(MODELS), default=HAIKU)
    asyncio.run(main(cast(str, parser.parse_args().model)))
