"""The model names the numbers of the sentences instead of copying them, measured (decision 0019).

    uv run --group embeddings --group lemmas python -m experiments.numbered

Every sentence of the passages has a number, the model writes numbers, and our code puts the text
of the terms in their place, the way the citations of the Claude API work inside. The service works
like that now (`answering/sentences.py`); here it stands against the copied quotes of the same model
(`experiments/copied.py`). About 0.10 USD for Haiku, 1.70 USD for Sonnet.
"""

import argparse
import asyncio
from collections.abc import Mapping, Sequence
from statistics import median
from typing import ClassVar, cast

from pydantic import BaseModel, ConfigDict

from experiments.copied import HAIKU, MODELS, run_copied
from konsultant_ai.answering import prompt
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import CheckedReply
from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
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

# As it was measured: the service has one more rule, on how to address a customer in Polish.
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


def messages(question: Question, titles: Mapping[str, str]) -> list[Message]:
    _, user = prompt.messages(question.item.question, question.passages, titles)
    return [{"role": "system", "content": SYSTEM}, user]


async def run_numbered(
    name: str, questions: Sequence[Question], titles: Mapping[str, str], way: str = "numbered"
) -> list[Record]:
    model = MODELS[name]
    sources = {source.id: source for source in load_sources(SOURCES)}

    def identity(question: Question) -> object:
        shown = messages(question, titles)
        return [*settings_of(model), Pointed.model_json_schema(), shown]

    async def pay(question: Question, request: str) -> Record:
        checked = CheckedReply(question.passages, sources)
        return await ask_model(
            model, question, messages(question, titles), checked, request, Pointed
        )

    return await answers(name, questions, kept(records_file(model, way), identity, pay))


def quoted_words(records: Sequence[Record]) -> float:
    answered = [record.citations for record in records if record.citations]
    return median(sum(len(c.text.split()) for c in citations) for citations in answered)


async def main(name: str) -> None:
    questions, sources = await load_questions()
    titles = {source.id: source.title for source in sources}
    pointed = await run_numbered(name, questions, titles)
    copied = await run_copied(name, questions, titles)
    print(*HEADER, sep="\n")
    print(table_row(f"{name}: copied quotes", questions, copied))
    print(table_row(f"{name}: numbers of sentences", questions, pointed))
    print(step_line("numbers instead of copied quotes", questions, copied, pointed))
    print(f"words quoted, median: copied {quoted_words(copied)}, numbers {quoted_words(pointed)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=list(MODELS), default=HAIKU)
    asyncio.run(main(cast(str, parser.parse_args().model)))
