"""Does the chosen judge give the same mark twice? (decision 0022)

    uv run python -m experiments.judge_again   # 15 minutes on an M3 Pro, free, needs Ollama

It reads the 15 labelled answers of the tuning part once more. The first marks are the kept ones of
`make judge`, so that has to run before. Printed: every pair of marks, and how a reply without a
mark ended: `length` means that the thinking used up every token.
"""

import asyncio
from contextlib import aclosing

from pydantic import ValidationError

from konsultant_ai.answering.gateway import Call, reply_pieces
from konsultant_ai.evaluation.compare_answers import request_id, settings_of
from konsultant_ai.evaluation.judge import (
    CANDIDATES,
    JUDGE,
    Verdict,
    kept_in,
    known_marks,
    labelled,
    sent,
)


async def main() -> None:
    model, cases = CANDIDATES[JUDGE], labelled("tuning")
    first = known_marks(kept_in(JUDGE))
    differ = 0
    for case in cases:
        before = first[request_id([settings_of(model), sent(case)])].good
        call = Call()
        async with aclosing(reply_pieces(model, sent(case), None, call, Verdict)) as pieces:
            raw = "".join([piece async for piece in pieces])
        try:
            again, end = Verdict.model_validate_json(raw).good, ""
        except ValidationError:
            again, end = False, f", no mark: {call.stop}, {call.tokens_out} tokens"
        differ += again != before
        print(f"{case.id}: good {before}, then {again}{end}", flush=True)
    print(f"{differ} of {len(cases)} marks differ")


if __name__ == "__main__":
    asyncio.run(main())
