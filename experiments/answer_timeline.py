"""Where the seconds of one answer go: thinking, copied quotes, the answer (decision 0019).

    uv run --group embeddings --group lemmas python experiments/answer_timeline.py

Six golden questions to Haiku with effort low, each with thinking and without it. Needs the
passages that `make compare-answers` keeps. Spends less than 0.02 USD.
"""

import asyncio
from collections.abc import Mapping
from time import perf_counter

from anthropic import AsyncAnthropic
from anthropic.types import ThinkingConfigParam

from konsultant_ai.answering.prompt import messages
from konsultant_ai.answering.reply import Reply
from konsultant_ai.config import Settings
from konsultant_ai.evaluation.compare_answers import Question, load_questions

ASKED = (0, 1, 3, 5, 9, 14)
WAYS: dict[str, ThinkingConfigParam] = {
    "thinking": {"type": "adaptive"},
    "no thinking": {"type": "disabled"},
}


async def timeline(
    client: AsyncAnthropic, question: Question, titles: Mapping[str, str], way: str
) -> str:
    system, user = messages(question.item.question, question.passages, titles)
    text, first, answer = "", 0.0, 0.0
    start = perf_counter()
    async with client.messages.stream(
        model="claude-haiku-5-5",
        max_tokens=16_000,
        system=system["content"],
        messages=[{"role": "user", "content": user["content"]}],
        thinking=WAYS[way],
        output_config={
            "effort": "low",
            "format": {"type": "json_schema", "schema": Reply.model_json_schema()},
        },
    ) as stream:
        async for event in stream:
            if event.type == "content_block_delta" and event.delta.type == "text_delta":
                text += event.delta.text
                first = first or perf_counter() - start
                if '"answer"' in text:
                    answer = answer or perf_counter() - start
        end = perf_counter() - start
        tokens = (await stream.get_final_message()).usage.output_tokens
    cells = [question.item.id, way, *(f"{s:.1f}" for s in (first, answer, end)), str(tokens)]
    return f"| {' | '.join(cells)} |"


async def main() -> None:
    questions, titles = await load_questions()
    key = Settings().anthropic_api_key
    print("| Question | Way | first quote, s | answer, s | end, s | tokens written |")
    print("|---|---|---|---|---|---|")
    async with AsyncAnthropic(api_key=key.get_secret_value() if key else None) as client:
        for number in ASKED:
            for way in WAYS:
                print(await timeline(client, questions[number], titles, way), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
