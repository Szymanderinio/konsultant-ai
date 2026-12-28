"""Two ways to keep a fast model from answering without a basis, measured (decision 0019).

    uv run --group embeddings --group lemmas python -m experiments.careful

Both start from Haiku without thinking and the numbers of sentences (`experiments/numbered.py`; run
it first with `--model "claude-haiku-5-5, effort low, no thinking"`):

- reasoned: in the same reply the model says whether its sentences are about what the customer asks,
  before it writes the answer;
- checked: a second, short call reads the question, the quoted sentences and the answer, and says
  whether the customer may read it. It never sees the other passages.

Spends about 0.15 USD.
"""

import asyncio
import json
from collections.abc import Mapping
from time import perf_counter
from typing import ClassVar

from pydantic import BaseModel, ConfigDict

from experiments.copied import HAIKU_DIRECT, MODELS
from experiments.numbered import SYSTEM as POINTING
from experiments.numbered import Pointed
from experiments.numbered import messages as pointing
from konsultant_ai.answering.gateway import Call, reply_pieces
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Citation, NoAnswerError, cited
from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.compare_answers import (
    HEADER,
    Outcome,
    Question,
    Record,
    answers,
    kept,
    known_records,
    load_questions,
    records_file,
    request_id,
    settings_of,
    table_row,
)

MODEL = MODELS[HAIKU_DIRECT]


class Reasoned(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    sentences: list[int]
    check: str
    enough: bool
    answer: str


class Verdict(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    reason: str
    ok: bool


REASONING = POINTING.replace(
    "2. Then write `answer`",
    """2. Then write `check`: one short sentence that compares what the customer asks with what
those sentences say. Is it the same insurance, the same situation, the same person and the same
insurer? Put true into `enough` only if they answer this very question. If not, put false and leave
`answer` empty.
3. Then write `answer`""",
).replace("3. If the passages", "4. If the passages")

CHECKING = """\
You check an answer before a customer of a contact centre for motor insurance reads it. You get the
customer's question, the sentences of the insurance terms or the law that the answer comes from,
with the names of their documents, and the answer.

Write `reason`: one short sentence. Then put true into `ok` only if both are so:

- the sentences are about what the customer asks: the same insurance (third-party liability, damage
  to one's own car and assistance are different ones), the same situation, the same person, and the
  same insurer when the customer names one;
- everything that the answer says is in the sentences."""


def reasoning(question: Question, titles: Mapping[str, str]) -> list[Message]:
    _, user = pointing(question, titles)
    return [{"role": "system", "content": REASONING}, user]


def checking(question: Question, reply: Record, titles: Mapping[str, str]) -> list[Message]:
    sentences = [
        f"{titles[c.document]}{f', {c.variant}' if c.variant else ''}: {c.text}"
        for c in reply.citations
    ]
    shown = json.dumps(
        {"question": question.item.question, "sentences": sentences, "answer": reply.answer},
        ensure_ascii=False,
        indent=1,
    )
    return [{"role": "system", "content": CHECKING}, {"role": "user", "content": shown}]


async def whole(sent: list[Message], shape: type[BaseModel]) -> tuple[str, float, float]:
    call, raw, start = Call(), "", perf_counter()
    async for piece in reply_pieces(MODEL, sent, Settings().anthropic_api_key, call, shape):
        raw += piece
    return raw, perf_counter() - start, call.usd


async def reasoned(questions: list[Question], titles: Mapping[str, str]) -> list[Record]:
    """The words could stream after `enough`; the time here is that of the whole reply."""
    sources = {source.id: source for source in load_sources(SOURCES)}

    def sent(question: Question) -> object:
        shown = reasoning(question, titles)
        return [*settings_of(MODEL), Reasoned.model_json_schema(), shown]

    async def ask(question: Question, request: str) -> Record:
        raw, seconds, usd = await whole(reasoning(question, titles), Reasoned)
        reply = Reasoned.model_validate_json(raw)
        outcome: Outcome = "not_in_terms"
        citations: list[Citation] = []
        try:
            quoted = cited(reply.sentences, question.passages, sources)
        except NoAnswerError as error:
            outcome = error.reason
        else:
            if reply.enough and reply.answer.strip():
                outcome, citations = "answered", quoted
        return Record(
            id=question.item.id,
            request=request,
            outcome=outcome,
            citations=citations,
            answer=reply.answer,
            checked_s=seconds if citations else None,
            whole_s=seconds,
            usd=usd,
            raw=raw,
        )

    return await answers("reasoned", questions, kept(records_file(MODEL, "reasoned"), sent, ask))


async def checked(questions: list[Question], titles: Mapping[str, str]) -> list[Record]:
    """The kept fast replies with the check after them: its time and its price are added."""
    fast = known_records(records_file(MODEL, "numbered"))

    def reply_to(question: Question) -> Record:
        shown = pointing(question, titles)
        return fast[request_id([*settings_of(MODEL), Pointed.model_json_schema(), shown])]

    def sent(question: Question) -> object:
        return [*settings_of(MODEL), checking(question, reply_to(question), titles)]

    async def ask(question: Question, request: str) -> Record:
        reply = reply_to(question)
        if reply.outcome != "answered":
            return reply.model_copy(update={"request": request})
        raw, seconds, usd = await whole(checking(question, reply, titles), Verdict)
        ok = Verdict.model_validate_json(raw).ok
        return Record(
            id=question.item.id,
            request=request,
            outcome="answered" if ok else "not_in_terms",
            citations=reply.citations if ok else [],
            answer=reply.answer,
            checked_s=reply.whole_s + seconds if ok else None,
            whole_s=reply.whole_s + seconds,
            usd=reply.usd + usd,
            raw=raw,
        )

    return await answers("checked", questions, kept(records_file(MODEL, "checked"), sent, ask))


async def main() -> None:
    questions, sources = await load_questions()
    titles = {source.id: source.title for source in sources}
    ways = await asyncio.gather(reasoned(questions, titles), checked(questions, titles))
    print(*HEADER, sep="\n")
    for name, records in zip(("reasoned", "checked"), ways, strict=True):
        print(table_row(name, questions, records))


if __name__ == "__main__":
    asyncio.run(main())
