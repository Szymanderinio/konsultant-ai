"""Bielik in two calls: one names the sentences, the next one sees only those and writes (M6).

    uv run --group embeddings --group lemmas python -m experiments.bielik_steps
    uv run --group embeddings --group lemmas python -m experiments.bielik_steps --judge

The rule was written before the first run: docs/spec.md, M6, "Bielik prepared better". Printed for
32 golden questions that are neither in the exam of the judge nor in the gate: how many pass the
code, and the seconds, in one call as the service asked it and in two. With `--judge` Gemma reads
the kept answers next to their quotes, and a question passes only when both agree. Free, needs
`make index` and Ollama. Every reply is kept in `data/cache/answers/`.
"""

import asyncio
import sys
from collections.abc import Sequence
from contextlib import aclosing
from html import escape
from statistics import median
from time import perf_counter

from pydantic import BaseModel

from konsultant_ai.answering.gateway import BIELIK, AnswerModel, Call, reply_pieces
from konsultant_ai.answering.prompt import Message, messages
from konsultant_ai.answering.reply import Citation, NoAnswerError, Reply, cited
from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation.compare_answers import (
    EVERY,
    Question,
    Record,
    answers,
    is_good,
    kept,
    kind_of,
    load_questions,
    records_file,
    run_model,
    settings_of,
)
from konsultant_ai.evaluation.gate import is_passed, load_rows
from konsultant_ai.evaluation.judge import CANDIDATES, JUDGE, MARKS, NO_MARK, Case, marks
from konsultant_ai.evaluation.labels import TO_LABEL, load_to_label

DEADLINE_S = 120

CHOOSE = """\
You help a contact centre for motor insurance. You get passages from the insurance terms and the law
that apply to one customer, and the customer's question. Every sentence of the passages has a number
before it, in square brackets. A long sentence can have several numbers.

Put into `sentences` the numbers of the sentences that a consultant needs to answer the question:
the one that answers it, and each one that gives a condition, a limit or a cost of that answer.
Leave out sentences that are only near the topic.

If the passages don't answer the question, leave `sentences` empty. Something that the passages
don't mention is not the same as something that the insurance doesn't cover.

A passage with a `variant` applies only to that variant of the insurance. When the customer names a
variant, use the passages of that variant and the ones without any."""

WRITE = """\
You answer customers of a contact centre for motor insurance. You get a question and the sentences
of the insurance terms that answer it. The heading of a quote names the variant or the part of the
insurance that it is about.

Write `answer` for the customer, in the language of the question. Say only what the quotes say:
every number, condition and limit of your answer is in them. Write one to three short, full
sentences in plain, everyday words. Speak to the customer directly, as "you". In Polish that is
always "ty" ("masz", "zgłoś", "Twoje auto"), never "Pan" or "Pani". Don't paste the wording of the
terms.

If the quotes don't answer the question, leave `answer` empty."""


class Chosen(BaseModel):
    sentences: list[int]


class Written(BaseModel):
    answer: str


async def whole(
    model: AnswerModel, sent: Sequence[Message], shape: type[BaseModel]
) -> tuple[str, float]:
    """The reply, and the seconds until its first piece."""
    start, first, raw = perf_counter(), 0.0, ""
    async with aclosing(reply_pieces(model, sent, None, Call(), shape)) as pieces:
        async for piece in pieces:
            first = first or perf_counter() - start
            raw += piece
    return raw, first


def shown(question: str, citations: Sequence[Citation]) -> str:
    quotes = "\n".join(
        f'<quote heading="{escape(c.variant)}">{escape(c.text, quote=False)}</quote>'
        for c in citations
    )
    return f"<quotes>\n{quotes}\n</quotes>\n\n<question>{escape(question, quote=False)}</question>"


def asked(question: Question, sources: Sequence[Source]) -> str:
    titles = {source.id: source.title for source in sources}
    return messages(question.item.question, question.passages, titles)[1]["content"]


async def two_calls(question: Question, sources: Sequence[Source], request: str) -> Record:
    start = perf_counter()
    citations: list[Citation] = []
    reply, checked_s = Reply(sentences=[], answer=""), None

    def record(outcome: str) -> Record:
        fields = {
            "id": question.item.id, "request": request, "outcome": outcome,
            "citations": citations, "answer": reply.answer, "checked_s": checked_s,
            "whole_s": perf_counter() - start, "usd": 0, "raw": reply.model_dump_json(),
        }  # fmt: skip
        return Record.model_validate(fields)

    async with asyncio.timeout(DEADLINE_S):
        choose: list[Message] = [
            {"role": "system", "content": CHOOSE},
            {"role": "user", "content": asked(question, sources)},
        ]
        raw, _ = await whole(BIELIK, choose, Chosen)
        try:
            numbers = Chosen.model_validate_json(raw).sentences
            citations = cited(numbers, question.passages, {s.id: s for s in sources})
        except ValueError:
            return record("broken")
        except NoAnswerError as error:
            return record(error.reason)
        reply = Reply(sentences=numbers, answer="")
        write: list[Message] = [
            {"role": "system", "content": WRITE},
            {"role": "user", "content": shown(question.item.question, citations)},
        ]
        before = perf_counter() - start
        raw, first = await whole(BIELIK, write, Written)
        try:
            reply = Reply(sentences=numbers, answer=Written.model_validate_json(raw).answer)
        except ValueError:
            return record("broken")
        checked_s = before + first
    return record("answered" if reply.answer.strip() else "not_in_terms")


def tuning(questions: Sequence[Question]) -> list[Question]:
    """What Bielik has already answered, without the exam of the judge and the gate."""
    closed = {row.id for row in load_rows()}
    closed |= {one.question_id for one in load_to_label(TO_LABEL) if one.part == "exam"}
    drawn = {q.item.id for start in (0, 1) for q in questions[start::EVERY]}
    return [q for q in questions if q.item.id in drawn - closed]


def line(name: str, questions: Sequence[Question], records: Sequence[Record]) -> str:
    pairs = list(zip(questions, records, strict=True))
    held = [(q, r) for q, r in pairs if kind_of(q) == "answerable"]
    said = [r for r in records if r.outcome == "answered"]
    first = median(r.checked_s for r in said if r.checked_s is not None)
    return (
        f"{name}: {sum(is_passed(q, r) for q, r in pairs)} of {len(pairs)} pass the code, right "
        f"quote {sum(is_good(q, r) for q, r in held)} of {len(held)}, answered {len(said)}, first "
        f"words {first:.1f} s, whole answer {median(r.whole_s for r in said):.1f} s (medians)"
    )


async def judged(name: str, questions: Sequence[Question], records: Sequence[Record]) -> str:
    """A question without an answer needs no judge: code has seen whether that is right."""
    said = [(q, r) for q, r in zip(questions, records, strict=True) if r.outcome == "answered"]
    cases = [Case(q.item.id, q.item.question, r.citations, r.answer, good=True) for q, r in said]
    given = await marks(CANDIDATES[JUDGE], cases, MARKS / "bielik-steps.jsonl")
    bad = {mark.id for mark in given if not mark.good}
    passed = [is_passed(q, r) for q, r in zip(questions, records, strict=True)]
    both = sum(ok and r.id not in bad for ok, r in zip(passed, records, strict=True))
    none = sum(mark.why.startswith(NO_MARK) for mark in given)
    return (
        f"{name}: {both} of {len(records)} pass the code and the judge; the judge calls "
        f"{len(bad)} of {len(said)} answers bad ({none} without a mark): {' '.join(sorted(bad))}"
    )


async def main(judge: bool) -> None:
    questions, sources = await load_questions()
    chosen = tuning(questions)

    async def ask(question: Question, request: str) -> Record:
        return await two_calls(question, sources, request)

    def sent(question: Question) -> object:
        return [*settings_of(BIELIK), CHOOSE, WRITE, asked(question, sources)]

    before = await run_model(BIELIK, chosen, sources)
    print(line("one call", chosen, before), flush=True)
    given = await answers("two calls", chosen, kept(records_file(BIELIK, "two-calls"), sent, ask))
    print(line("two calls", chosen, given), flush=True)
    if judge:
        print(await judged("one call", chosen, before), flush=True)
        print(await judged("two calls", chosen, given))


if __name__ == "__main__":
    asyncio.run(main("--judge" in sys.argv))
