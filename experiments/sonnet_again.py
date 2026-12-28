"""Sonnet with copied quotes and with numbers of sentences, each asked twice more (decision 0019).

    uv run --group embeddings --group lemmas python -m experiments.sonnet_again

One run does not show what is chance: Haiku, asked twice, changed its mark on 7 of 137 questions.
The first runs are those of `make compare-answers` and `experiments/numbered.py`. About 8 USD.
"""

import asyncio
from collections.abc import Sequence

from experiments.numbered import Pointed, ask
from experiments.numbered import messages as numbered_messages
from konsultant_ai.answering.prompt import messages
from konsultant_ai.answering.reply import Reply
from konsultant_ai.evaluation.compare_answers import (
    MODELS,
    SONNET,
    Question,
    Record,
    answers,
    ask_model,
    is_right,
    kept,
    kind_of,
    known_records,
    load_questions,
    records_file,
    settings_of,
)
from konsultant_ai.evaluation.metrics import sign_test

RUNS = 3
AT_ONCE = 4  # questions of one run
WAYS = ("copied", "numbers")


def is_good(question: Question, record: Record) -> bool:
    """The right quote when the passages hold the answer, no answer when they do not."""
    if kind_of(question) == "answerable":
        return is_right(question, record)
    return record.outcome != "answered"


async def run(
    way: str, number: int, questions: Sequence[Question], titles: dict[str, str]
) -> dict[str, Record]:
    model = MODELS[SONNET]

    def sent(question: Question) -> object:
        if way == "numbers":
            shape, shown = Pointed.model_json_schema(), numbered_messages(question, titles)
        else:
            shape = Reply.model_json_schema()
            shown = messages(question.item.question, question.passages, titles)
        return [*settings_of(model), shape, shown]

    async def pay(question: Question, request: str) -> Record:
        if way == "numbers":
            return await ask(SONNET, question, titles, request)
        return await ask_model(model, question, titles, request)

    first = "numbered" if way == "numbers" else ""
    file = records_file(model, first if number == 1 else f"{way}-run-{number}")
    if number == 1:
        return {record.id: record for record in known_records(file).values()}
    ask_kept = kept(file, sent, pay)
    name = f"{way}, run {number}"
    parts = [answers(name, questions[start::AT_ONCE], ask_kept) for start in range(AT_ONCE)]
    return {record.id: record for part in await asyncio.gather(*parts) for record in part}


async def main() -> None:
    questions, titles = await load_questions()
    asked = [(way, number) for way in WAYS for number in range(1, RUNS + 1)]
    done = await asyncio.gather(*(run(way, number, questions, titles) for way, number in asked))
    runs = dict(zip(asked, done, strict=True))
    for (way, number), records in runs.items():
        marks = [is_good(question, records[question.item.id]) for question in questions]
        usd = sum(record.usd for record in records.values())
        print(f"{way}, run {number}: {sum(marks)} of {len(marks)} good, {usd:.2f} USD")

    def times_good(way: str, question: Question) -> int:
        kept_runs = [runs[way, number] for number in range(1, RUNS + 1)]
        return sum(is_good(question, records[question.item.id]) for records in kept_runs)

    marks = {q.item.id: (times_good("copied", q), times_good("numbers", q)) for q in questions}
    changed = [sum(0 < mark[way] < RUNS for mark in marks.values()) for way in (0, 1)]
    print(f"questions with different marks between the runs: copied, numbers = {changed}")
    gained = [name for name, (copied, numbers) in marks.items() if numbers >= 2 > copied]
    lost = [name for name, (copied, numbers) in marks.items() if copied >= 2 > numbers]
    print(f"numbers instead of copied, two of three runs: gained {gained}, lost {lost}")
    print(f"p = {sign_test(len(gained), len(lost)):.3f}")


if __name__ == "__main__":
    asyncio.run(main())
