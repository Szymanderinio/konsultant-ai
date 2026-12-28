"""The whole path as a customer waits for it: `POST /answers`, the search and the model together.

    make dev, and in another terminal: uv run python -m experiments.over_http

Every sixth answerable question of the golden set, one after another; about 0.25 USD.
"""

import json
from statistics import median
from time import perf_counter

import httpx

from konsultant_ai.evaluation.golden import GOLDEN, load_golden

EVERY = 6
MOST = 20


def main() -> None:
    items = [item for item in load_golden(GOLDEN) if item.kind == "answerable"][::EVERY][:MOST]
    waits: list[tuple[float, float]] = []
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=60) as client:
        for item in items:
            # A question about the OC statute has no insurer; any customer can ask it.
            asked = {
                "question": item.question,
                "insurer": item.insurer or "PZU",
                "language": item.lang,
            }
            start, first, event = perf_counter(), 0.0, ""
            with client.stream("POST", "/answers", json=asked) as response:
                _ = response.raise_for_status()
                for line in response.iter_lines():
                    if line.startswith("event:"):
                        event = line.removeprefix("event:").strip()
                    if line.startswith("data:") and not first:
                        first = perf_counter() - start
            whole = perf_counter() - start
            print(json.dumps({"id": item.id, "ending": event, "first_s": first, "whole_s": whole}))
            if event == "done":
                waits.append((first, whole))
    for name, seconds in zip(("first text", "whole answer"), zip(*waits, strict=True), strict=True):
        print(f"{name}: median {median(seconds):.1f} s, slowest {max(seconds):.1f} s")
    print(f"answered: {len(waits)} of {len(items)}")


if __name__ == "__main__":
    main()
