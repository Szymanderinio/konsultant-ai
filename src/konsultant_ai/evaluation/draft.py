"""Draft golden-set items with Claude. Agents that did not draft an item review it before it enters
the set.

Per document, Claude reads the text of every page and proposes questions, each with the page and a
verbatim quote that answers it; one more call proposes questions the corpus does not answer.
Every draft is checked at once: its quote must occur on its page (`quote_problems`), so a made-up
quote is flagged before review. Decision 0008 records the model and the cost estimate.
Every paid response goes to `data/cache/draft-responses.jsonl` as it arrives, so a crash later in
the run does not lose it.

    uv run python -m konsultant_ai.evaluation.draft          # count tokens (free), print the cost
    uv run python -m konsultant_ai.evaluation.draft --run    # spend: write eval/drafts/
"""

import argparse
import json
import sys
from collections.abc import Iterator
from typing import Literal, cast

import anthropic
from anthropic.types import Message
from pydantic import BaseModel

from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import CONVERTED, ROOT, SOURCES
from konsultant_ai.corpus.sources import Source, load_sources
from konsultant_ai.evaluation.golden import GoldenItem, quotes_not_found

DRAFTS = ROOT / "eval" / "drafts"
RESPONSES = ROOT / "data" / "cache" / "draft-responses.jsonl"
MODEL = "claude-sonnet-5-6"
# USD per million tokens; https://platform.claude.com/docs/en/about-claude/pricing, 2026-12-22.
PRICE_IN, PRICE_OUT = 2.0, 10.0
MAX_TOKENS = 16_000
ATTEMPTS = 2

# (Polish, English) answerable questions per document: 60 and 15 in total.
PLAN: dict[str, tuple[int, int]] = {
    "oc-ustawa": (12, 3),
    "allianz-ac": (10, 2),
    "pzu-auto": (12, 3),
    "allianz-assistance": (9, 2),
    "generali-assistance": (9, 3),
    "uniqa-assistance": (8, 2),
}
UNANSWERABLE = 15

ANSWERABLE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "lang": {"type": "string", "enum": ["pl", "en"]},
                    "page": {"type": "integer"},
                    "quote": {"type": "string"},
                    "answer": {"type": "string"},
                    # A short last property: on later models a long last one can cut an array short.
                    "topic": {"type": "string"},
                },
                "required": ["question", "lang", "page", "quote", "answer", "topic"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}

UNANSWERABLE_SCHEMA: dict[str, object] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "answer": {"type": "string"},
                    "why_not_covered": {"type": "string"},
                    "topic": {"type": "string"},
                },
                "required": ["question", "answer", "why_not_covered", "topic"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}

SYSTEM = (
    "You write evaluation questions for a Polish motor-insurance customer-service assistant. "
    "The assistant may answer only from the insurer's documents, with a citation. "
    "Questions sound like real customers on the phone or in chat: plain words, concrete "
    "situations, no paragraph numbers in the question. Each answerable question is answered by "
    "one passage: "
    "copy that passage word for word as `quote` (one to three sentences, exactly as in the text, "
    "no ellipsis, no changes), give its `page`, and write `answer` as the consultant would say it. "
    "Spread the questions over the whole document: coverage, exclusions, limits, deadlines, "
    "duties of the customer, how to report a claim."
)


class DraftItem(BaseModel):
    document: str | None
    lang: Literal["pl", "en"]
    kind: Literal["answerable", "unanswerable"]
    question: str
    page: int | None
    quote: str | None
    answer: str
    topic: str
    note: str


def pages_text(doc_id: str) -> str:
    path = CONVERTED / f"{doc_id}.pages.json"
    pages = cast(dict[str, str], json.loads(path.read_text(encoding="utf-8")))
    return "\n\n".join(f"[strona {page}]\n{text}" for page, text in pages.items())


def answerable_prompt(source: Source, polish: int, english: int) -> str:
    return (
        f"Document: {source.title} ({source.publisher}). Pages are marked [strona N].\n\n"
        f"{pages_text(source.id)}\n\n"
        f"Write {polish} questions in Polish (lang 'pl') and {english} questions in English "
        "(lang 'en', asked by a foreigner living in Poland; the quote stays in Polish, "
        "the answer is in English)."
    )


def unanswerable_prompt(sources: list[Source]) -> str:
    listing = "\n".join(f"- {s.title} ({s.publisher}, {s.scope})" for s in sources)
    return (
        f"The assistant's documents are only these:\n{listing}\n\n"
        f"Write {UNANSWERABLE} questions in Polish that a customer of a motor insurer might ask "
        "but that these documents do not answer: prices and premiums, the status of a specific "
        "claim, other insurers' products, home or life insurance, legal advice about a court case, "
        "tax. `answer` is what the assistant should say: that it cannot answer from the documents "
        "and will hand the case to a consultant. `why_not_covered` says in a few words why."
    )


def attempts(
    client: anthropic.Anthropic, prompt: str, schema: dict[str, object]
) -> Iterator[Message]:
    """The responses to one structured call, the usable one last. Every response is billed; the SDK
    does not retry a `schema_enforcement_failed` stop, so this does."""
    for _ in range(ATTEMPTS):
        message = client.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            messages=[{"role": "user", "content": prompt}],
            output_config={"format": {"type": "json_schema", "schema": schema}},
        )
        yield message
        if message.stop_reason == "end_turn":
            return
        print(f"  stop_reason {message.stop_reason}, retrying", file=sys.stderr)
    raise RuntimeError(f"no usable output after {ATTEMPTS} attempts")


def items_of(message: Message) -> list[dict[str, object]]:
    texts = [block.text for block in message.content if block.type == "text"]
    data = cast(dict[str, list[dict[str, object]]], json.loads(texts[-1]))
    return data["items"]


def cost_usd(tokens_in: int, tokens_out: int) -> float:
    return (tokens_in * PRICE_IN + tokens_out * PRICE_OUT) / 1_000_000


def save_response(message: Message) -> None:
    RESPONSES.parent.mkdir(parents=True, exist_ok=True)
    with RESPONSES.open("a", encoding="utf-8") as out:
        _ = out.write(message.model_dump_json() + "\n")


def to_golden(item: DraftItem, number: int) -> GoldenItem:
    return GoldenItem(
        id=f"q{number:03d}",
        lang=item.lang,
        kind=item.kind,
        question=item.question,
        document=item.document,
        page=item.page,
        quote=item.quote,
        answer=item.answer,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--run", action="store_true", help="call the API and spend")
    run = cast(bool, parser.parse_args(argv).run)
    key = Settings().anthropic_api_key
    if key is None:
        print("ANTHROPIC_API_KEY is not set (.env)", file=sys.stderr)
        return 1
    client = anthropic.Anthropic(api_key=key.get_secret_value())
    sources = load_sources(SOURCES)
    prompts = [
        (s, answerable_prompt(s, *PLAN[s.id]), ANSWERABLE_SCHEMA) for s in sources if s.id in PLAN
    ]
    counted = sum(
        client.messages.count_tokens(
            model=MODEL, system=SYSTEM, messages=[{"role": "user", "content": p}]
        ).input_tokens
        for _, p, _ in prompts
    )
    print(f"input tokens (counted, free): {counted}; output expected ~25 000")
    print(f"estimate: {cost_usd(counted, 25_000):.2f} USD with {MODEL}")
    if not run:
        return 0

    drafts: list[DraftItem] = []
    used_in = used_out = 0
    jobs: list[tuple[Source | None, str, dict[str, object]]] = [*prompts]
    jobs.append((None, unanswerable_prompt(sources), UNANSWERABLE_SCHEMA))
    for source, prompt, schema in jobs:
        print(f"drafting: {source.id if source else 'unanswerable'}")
        items: list[dict[str, object]] = []
        for message in attempts(client, prompt, schema):
            save_response(message)
            used_in += message.usage.input_tokens
            used_out += message.usage.output_tokens
            items = items_of(message) if message.stop_reason == "end_turn" else []
        for raw in items:
            if source is None:
                fields = {"document": None, "lang": "pl", "kind": "unanswerable", "page": None,
                          "quote": None, "note": raw.pop("why_not_covered")}  # fmt: skip
            else:
                fields = {"document": source.id, "kind": "answerable", "note": ""}
            drafts.append(DraftItem.model_validate({**raw, **fields}))

    golden = [to_golden(d, n) for n, d in enumerate(drafts, start=1)]
    flagged = {item.id for item in quotes_not_found(golden, CONVERTED)}
    DRAFTS.mkdir(parents=True, exist_ok=True)
    with (DRAFTS / "golden-draft.jsonl").open("w", encoding="utf-8") as out:
        for item, draft in zip(golden, drafts, strict=True):
            record = {**item.model_dump(), "topic": draft.topic, "note": draft.note,
                      "quote_check": "not found" if item.id in flagged else "ok"}  # fmt: skip
            _ = out.write(json.dumps(record, ensure_ascii=False) + "\n")
    run_info = {
        "model": MODEL,
        "input_tokens": used_in,
        "output_tokens": used_out,
        "cost_usd": round(cost_usd(used_in, used_out), 4),
        "drafts": len(drafts),
        "quotes_not_found": len(flagged),
    }
    (DRAFTS / "run.json").write_text(json.dumps(run_info, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(run_info))
    return 0


if __name__ == "__main__":
    sys.exit(main())
