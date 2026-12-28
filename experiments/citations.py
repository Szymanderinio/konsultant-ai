"""The citations of the Claude API against quotes in our own JSON, measured (decision 0019).

    uv run --group embeddings --group lemmas python -m experiments.citations

With citations the API finds the quoted text itself, and each quote comes after the words that it
supports. Only Claude has them. The same model, effort, passages and marks as in
`experiments/copied.py`; run that first. Spends about 0.10 USD.
"""

import asyncio
import json
from collections.abc import Mapping
from time import perf_counter

from anthropic import AsyncAnthropic
from anthropic.types import CitationCharLocation, DocumentBlockParam, TextBlockParam

from experiments.copied import HAIKU, run_copied
from konsultant_ai.answering.reply import Citation
from konsultant_ai.config import Settings
from konsultant_ai.evaluation.compare_answers import (
    HEADER,
    RECORDS,
    Outcome,
    Question,
    Record,
    answers,
    kept,
    load_questions,
    step_line,
    table_row,
)

MODEL = "claude-haiku-5-5"
USD_IN, USD_OUT = 0.10e-6, 0.50e-6  # per token; platform.claude.com pricing, 2026-12-28
NOT_IN_TERMS = "NOT_IN_TERMS"
# The rules of `experiments/copied.py`, with citations in the place of `quotes`.
SYSTEM = f"""\
You answer customers of a contact centre for motor insurance. You get passages from the insurance
terms and the law that apply to this customer, and the customer's question.

1. Answer only from the passages, and cite the sentences that answer the question.
2. Write for the customer, in the language of the question. Write one to three short, full sentences
in plain, everyday words. Speak to the customer directly, as "you": tell them what to do, what they
get and by when. Don't paste the wording of the terms and don't mention passages.
3. If the passages don't answer the question, write only {NOT_IN_TERMS}. Something that the passages
don't mention is not the same as something that the insurance doesn't cover, so never conclude that
from their silence. Don't use what you know from elsewhere. Do the same when the passages contradict
each other on what the customer asks.

A passage with a variant applies only to that variant of the insurance. When the customer names a
variant, use the passages of that variant and the ones without any."""


def content(
    question: Question, titles: Mapping[str, str]
) -> list[DocumentBlockParam | TextBlockParam]:
    documents: list[DocumentBlockParam | TextBlockParam] = [
        {
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": passage.text},
            "title": titles[passage.document],
            "context": f"Variant: {passage.variant}" if passage.variant else None,
            "citations": {"enabled": True},
        }
        for passage in question.passages
    ]
    return [*documents, {"type": "text", "text": question.item.question}]


async def ask(
    client: AsyncAnthropic, question: Question, titles: Mapping[str, str], request: str
) -> Record:
    """`checked_s` is the first citation: before it no text has a quote."""
    blocks: list[tuple[str, int]] = []
    citations: list[Citation] = []
    checked_s: float | None = None
    start = perf_counter()
    async with client.messages.stream(
        model=MODEL,
        max_tokens=16_000,
        system=SYSTEM,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": content(question, titles)}],
    ) as stream:
        async for event in stream:
            if event.type != "content_block_delta" or event.delta.type != "citations_delta":
                continue
            checked_s = checked_s or perf_counter() - start
            if isinstance(cited := event.delta.citation, CitationCharLocation):
                passage = question.passages[cited.document_index]
                page = passage.page_at(cited.start_char_index)
                citations.append(
                    Citation(passage.document, passage.variant, page, cited.cited_text)
                )
        message = await stream.get_final_message()
    whole_s = perf_counter() - start
    for block in message.content:
        if block.type == "text":
            blocks.append((block.text, len(block.citations or [])))
    answer = "".join(text for text, _ in blocks)
    outcome: Outcome = "answered" if citations else "broken"
    if answer.strip() == NOT_IN_TERMS:
        outcome = "not_in_terms"
    return Record(
        id=question.item.id,
        request=request,
        outcome=outcome,
        citations=citations,
        answer=answer,
        checked_s=checked_s,
        whole_s=whole_s,
        usd=message.usage.input_tokens * USD_IN + message.usage.output_tokens * USD_OUT,
        raw=json.dumps(blocks, ensure_ascii=False),
    )


async def main() -> None:
    questions, sources = await load_questions()
    titles = {source.id: source.title for source in sources}
    key = Settings().anthropic_api_key
    async with AsyncAnthropic(api_key=key.get_secret_value() if key else None) as client:

        def sent(question: Question) -> object:
            return [MODEL, "low", SYSTEM, content(question, titles)]

        async def ask_kept(question: Question, request: str) -> Record:
            return await ask(client, question, titles, request)

        file = RECORDS / "haiku-citations.jsonl"
        cited = await answers("citations", questions, kept(file, sent, ask_kept))
    quoted = await run_copied(HAIKU, questions, titles)
    print(*HEADER, sep="\n")
    print(table_row("quotes in our JSON", questions, quoted))
    print(table_row("citations of the API", questions, cited))
    print(step_line("citations instead of quotes in JSON", questions, quoted, cited))


if __name__ == "__main__":
    asyncio.run(main())
