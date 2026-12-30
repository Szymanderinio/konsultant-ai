"""Do the words of the service's answers say what their quotes say? (docs/spec.md, M6)

    uv run --group embeddings --group lemmas python -m experiments.words_of_answers

The judge of decision 0022 reads every answer of Claude Sonnet 5.6 kept by `make compare-answers`,
next to its quotes. About an hour on an M3 Pro, free, needs `make index` and Ollama; the marks are
kept in `data/cache/judge/`, so a stopped run goes on where it was. Printed: how many answers the
judge calls bad among those that code calls good and among the others, and each bad one with its
reason, to be read by a person.
"""

import asyncio

from konsultant_ai.answering.gateway import SONNET
from konsultant_ai.evaluation.compare_answers import is_good, load_questions, run_model
from konsultant_ai.evaluation.judge import CANDIDATES, JUDGE, MARKS, NO_MARK, Case, marks


async def main() -> None:
    questions, sources = await load_questions()
    records = await run_model(SONNET, questions, sources)
    said = [(q, r) for q, r in zip(questions, records, strict=True) if r.outcome == "answered"]
    cases = [
        Case(r.id, q.item.question, r.citations, r.answer, good=is_good(q, r)) for q, r in said
    ]
    given = await marks(CANDIDATES[JUDGE], cases, MARKS / "words-of-sonnet.jsonl")
    for name, right_quote in (("right quote", True), ("another quote", False)):
        group = [mark for case, mark in zip(cases, given, strict=True) if case.good is right_quote]
        silent = sum(mark.why.startswith(NO_MARK) for mark in group)
        bad = sum(not mark.good for mark in group)
        print(f"{name}: {bad} of {len(group)} answers called bad, {silent} of them without a mark")
    for case, mark in zip(cases, given, strict=True):
        if not mark.good:
            quotes = " / ".join(quote.text for quote in case.citations)
            print(f"\n{case.id} {mark.why}\n  Q: {case.question}\n  A: {case.answer}\n  > {quotes}")


if __name__ == "__main__":
    asyncio.run(main())
