"""Does a batch answer like the live service? (decision 0021)

    uv run --group embeddings --group lemmas python -m experiments.batch_and_live

The same 137 questions, asked live and in a batch: which are good on one side only, and how many
replies have the same words. Free after `make compare-answers` and `make compare-answers BATCH=1`,
which keep their replies; before them it pays for both. Needs `make index`.
"""

import asyncio

from konsultant_ai.answering.gateway import ANSWERS_WITH
from konsultant_ai.evaluation.compare_answers import (
    AT_ONCE,
    is_good,
    load_questions,
    run_batch,
    run_model,
)


async def main() -> None:
    questions, sources = await load_questions()
    live = await run_model(ANSWERS_WITH, questions, sources, AT_ONCE)
    batch = await run_batch(ANSWERS_WITH, questions, sources)
    for name, records in (("live", live), ("batch", batch)):
        good = sum(is_good(q, r) for q, r in zip(questions, records, strict=True))
        print(f"{name}: good {good} of {len(records)}, {sum(r.usd for r in records):.2f} USD")
    both = list(zip(questions, live, batch, strict=True))
    differ = [q.item.id for q, one, other in both if is_good(q, one) != is_good(q, other)]
    print(f"another mark: {len(differ)} {differ}")
    print(f"the same words: {sum(one.answer == other.answer for _, one, other in both)}")


if __name__ == "__main__":
    asyncio.run(main())
