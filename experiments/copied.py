"""The first way of quoting: the model copies its sentences out of the passages (decision 0019).

    uv run --group embeddings --group lemmas python -m experiments.copied

Our code looks each quote up in its passage, word for word. The service now takes numbers of
sentences instead (`answering/sentences.py`); this keeps the start that the other ways are measured
against, with the prompt and the reply it was measured with. Every paid answer is kept; asking all
again spends about 2.80 USD.
"""

import asyncio
import re
from collections.abc import Mapping, Sequence
from html import escape
from typing import ClassVar, cast

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic_core import from_json

from konsultant_ai.answering.gateway import AnswerModel
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Citation, NoAnswerError
from konsultant_ai.evaluation.compare_answers import (
    HEADER,
    Question,
    Record,
    answers,
    ask_model,
    kept,
    load_questions,
    records_file,
    settings_of,
    step_line,
    table_row,
)
from konsultant_ai.retrieval.chunking import Chunk

_NAME = "anthropic/claude-haiku-5-5"
HAIKU = "claude-haiku-5-5, effort low"
HAIKU_DIRECT = "claude-haiku-5-5, effort low, no thinking"
HAIKU_MEDIUM = "claude-haiku-5-5, effort medium"
SONNET = "claude-sonnet-5-6, effort low"
MODELS = {
    HAIKU: AnswerModel(_NAME, first_words_s=60, effort="low"),
    HAIKU_DIRECT: AnswerModel(_NAME, first_words_s=60, effort="low", thinking=False),
    HAIKU_MEDIUM: AnswerModel(_NAME, first_words_s=60, effort="medium"),
    SONNET: AnswerModel("anthropic/claude-sonnet-5-6", first_words_s=60, effort="low"),
}
SYSTEM = """\
You answer customers of a contact centre for motor insurance. You get passages from the insurance
terms and the law that apply to this customer, and the customer's question.

1. Copy into `quotes` the sentences that answer the question, each with the number of its passage.
Copy them word for word, in the language of the passage. Don't shorten a sentence, don't join
sentences from different places and don't correct anything.
2. Then write `answer` for the customer, in the language of the question. Use only what the quotes
say. Write one to three short, full sentences in plain, everyday words. Speak to the customer
directly, as "you": tell them what to do, what they get and by when. Don't paste the wording of the
terms and don't mention passages or quotes.
3. If the passages don't answer the question, leave `quotes` and `answer` empty. Something that the
passages don't mention is not the same as something that the insurance doesn't cover, so never
conclude that from their silence. Don't use what you know from elsewhere. Do the same when the
passages contradict each other on what the customer asks.

A passage with a `variant` applies only to that variant of the insurance. When the customer names a
variant, use the passages of that variant and the ones without any."""


_QUOTATION_MARKS = str.maketrans("„”“", '"""')


class Quote(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    passage: int
    text: str


class Reply(BaseModel):
    """The order of the fields is the order in which the model writes them."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    quotes: list[Quote]
    answer: str


def cite(quote: Quote, passages: Sequence[Chunk]) -> Citation | None:
    """The place of the quote in its passage, or None when it is not there word for word. Line
    breaks and the style of quotation marks do not count."""
    words = quote.text.translate(_QUOTATION_MARKS).split()
    if not words or not 1 <= quote.passage <= len(passages):
        return None
    passage = passages[quote.passage - 1]
    pattern = r"\s+".join(re.escape(word) for word in words)
    found = re.search(pattern, passage.text.translate(_QUOTATION_MARKS))
    if found is None:
        return None
    text = passage.text[found.start() : found.end()]
    return Citation(passage.document, passage.variant, passage.page_at(found.start()), text)


class CopiedReply:
    """Takes the reply piece by piece; no word comes out before every quote has been found."""

    def __init__(self, passages: Sequence[Chunk]) -> None:
        self.citations: list[Citation] = []
        self.answer: str = ""
        self._raw: str = ""
        self._passages: Sequence[Chunk] = passages

    def add(self, piece: str) -> str:
        self._raw += piece
        read = cast(object, from_json(self._raw or "{}", allow_partial="trailing-strings"))
        if not isinstance(read, dict) or "answer" not in read:
            return ""
        reply = Reply.model_validate(read)
        if not self.citations:
            if not reply.quotes:
                raise NoAnswerError("not_in_terms")
            found = [cite(quote, self._passages) for quote in reply.quotes]
            self.citations = [citation for citation in found if citation is not None]
            if len(self.citations) < len(found):
                self.citations = []
                raise NoAnswerError("broken")
        new = reply.answer[len(self.answer) :]
        self.answer = reply.answer
        return new

    def end(self) -> None:
        if not self.answer.strip():
            raise NoAnswerError("broken")


def messages(question: str, passages: Sequence[Chunk], titles: Mapping[str, str]) -> list[Message]:
    """`titles` names each document as a customer would see it."""
    shown = "\n".join(
        f"<passage {_attributes(number, passage, titles)}>\n{passage.text}\n</passage>"
        for number, passage in enumerate(passages, start=1)
    )
    content = f"<passages>\n{shown}\n</passages>\n\n<question>{question}</question>"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}]


def _attributes(number: int, passage: Chunk, titles: Mapping[str, str]) -> str:
    named = {"number": str(number), "document": titles[passage.document]}
    if passage.variant:
        named["variant"] = passage.variant
    return " ".join(f'{name}="{escape(value)}"' for name, value in named.items())


def made_up(question: Question, record: Record) -> bool:
    """At least one of its quotes is not in its passage."""
    try:
        quotes = Reply.model_validate_json(record.raw).quotes
    except ValidationError:
        return False
    return any(cite(quote, question.passages) is None for quote in quotes)


async def run_copied(
    name: str, questions: Sequence[Question], titles: Mapping[str, str], way: str = ""
) -> list[Record]:
    model = MODELS[name]

    def sent(question: Question) -> list[Message]:
        return messages(question.item.question, question.passages, titles)

    def identity(question: Question) -> object:
        return [*settings_of(model), Reply.model_json_schema(), sent(question)]

    async def pay(question: Question, request: str) -> Record:
        checked = CopiedReply(question.passages)
        return await ask_model(model, question, sent(question), checked, request, Reply)

    return await answers(name, questions, kept(records_file(model, way), identity, pay))


async def main() -> None:
    questions, sources = await load_questions()
    titles = {source.id: source.title for source in sources}
    done = await asyncio.gather(*(run_copied(name, questions, titles) for name in MODELS))
    again = await run_copied(HAIKU, questions, titles, "again")
    print(*HEADER, sep="\n")
    for name, records in [*zip(MODELS, done, strict=True), (f"{HAIKU}, asked again", again)]:
        print(table_row(name, questions, records))
        count = sum(made_up(q, r) for q, r in zip(questions, records, strict=True))
        print(f"  with a made-up quote: {count} of {len(records)}")
    runs = dict(zip(MODELS, done, strict=True))
    print(step_line("Haiku with effort medium", questions, runs[HAIKU], runs[HAIKU_MEDIUM]))
    print(step_line("Sonnet instead of Haiku", questions, runs[HAIKU], runs[SONNET]))
    print(step_line("Sonnet instead of Haiku asked again", questions, again, runs[SONNET]))


if __name__ == "__main__":
    asyncio.run(main())
