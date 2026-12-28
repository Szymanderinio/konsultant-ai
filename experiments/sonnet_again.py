"""Sonnet with copied quotes and with numbers of sentences, three runs of each (decision 0019).

    uv run --group embeddings --group lemmas python -m experiments.sonnet_again

One run does not show what is chance: Haiku, asked twice, changed its mark on 7 of 137 questions.
The first runs are those of `experiments/copied.py` and `experiments/numbered.py`. About 8 USD.
"""

import asyncio

from experiments.copied import SONNET, run_copied
from experiments.numbered import run_numbered
from konsultant_ai.evaluation.compare_answers import Question, Record, is_good, load_questions
from konsultant_ai.evaluation.metrics import sign_test

RUNS = 3
AT_ONCE = 4  # questions of one run
WAYS = ("copied", "numbers")


async def run(
    way: str, number: int, questions: list[Question], titles: dict[str, str]
) -> dict[str, Record]:
    first = "numbered" if way == "numbers" else ""
    file = first if number == 1 else f"{way}-run-{number}"
    ask = run_numbered if way == "numbers" else run_copied
    parts = [ask(SONNET, questions[start::AT_ONCE], titles, file) for start in range(AT_ONCE)]
    return {record.id: record for part in await asyncio.gather(*parts) for record in part}


async def main() -> None:
    questions, sources = await load_questions()
    titles = {source.id: source.title for source in sources}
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
