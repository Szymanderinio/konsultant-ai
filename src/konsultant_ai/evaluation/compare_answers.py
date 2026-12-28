"""Compare the answering models on the golden set (decision 0019).

    uv run --group embeddings --group lemmas python -m konsultant_ai.evaluation.compare_answers

Every question goes to every model with the five passages that the service's search finds, one
question at a time per model, so that the times are those of one customer. Needs `make index` and
the Claude key. Every paid answer is kept in `data/cache/answers/`, and a second run asks only what
has changed.
"""

import argparse
import asyncio
import hashlib
import json
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import ClassVar, Literal, cast

from pydantic import BaseModel, ConfigDict, TypeAdapter
from qdrant_client import AsyncQdrantClient

from konsultant_ai.answering.gateway import AnswerModel, Call, reply_pieces
from konsultant_ai.answering.prompt import messages
from konsultant_ai.answering.reply import (
    CheckedReply,
    Citation,
    NoAnswerError,
    Reason,
    Reply,
)
from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import ROOT, SOURCES
from konsultant_ai.corpus.sources import Source, load_sources
from konsultant_ai.evaluation.compare import holds_answer
from konsultant_ai.evaluation.compare_search import p95
from konsultant_ai.evaluation.golden import (
    GOLDEN,
    GoldenItem,
    load_golden,
    normalize,
    search_scope,
)
from konsultant_ai.evaluation.metrics import sign_test
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.lemmas import lemmatizer
from konsultant_ai.retrieval.models import BGE_M3, encoder
from konsultant_ai.retrieval.rerank import BGE, reranker
from konsultant_ai.retrieval.terms import INDEX, QDRANT_TIMEOUT_S, TermsSearch

PASSAGES = ROOT / "data" / "cache" / "passages.json"
RECORDS = ROOT / "data" / "cache" / "answers"
DEADLINE_S = 60

HAIKU = "claude-haiku-5-5, effort low"
HAIKU_DIRECT = "claude-haiku-5-5, effort low, no thinking"
HAIKU_MEDIUM = "claude-haiku-5-5, effort medium"
SONNET = "claude-sonnet-5-6, effort low"
MODELS = {
    HAIKU: AnswerModel("anthropic/claude-haiku-5-5", "low"),
    HAIKU_DIRECT: AnswerModel("anthropic/claude-haiku-5-5", "low", thinking=False),
    HAIKU_MEDIUM: AnswerModel("anthropic/claude-haiku-5-5", "medium"),
    SONNET: AnswerModel("anthropic/claude-sonnet-5-6", "low"),
}
# Written before the first run (decision 0019): the simpler way, then the other one.
STEPS = (
    ("Haiku with effort medium instead of low", HAIKU, HAIKU_MEDIUM),
    ("Sonnet instead of Haiku", HAIKU, SONNET),
)

type Kind = Literal["answerable", "unanswerable", "not found"]
type Outcome = Reason | Literal["answered"]


@dataclass(frozen=True, slots=True)
class Question:
    item: GoldenItem
    passages: list[Chunk]


class Record(BaseModel):
    """One answer. The seconds count from sending the question with its passages."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str
    request: str
    outcome: Outcome
    citations: list[Citation]
    answer: str
    checked_s: float | None  # the first words, their quotes already checked
    whole_s: float
    usd: float
    raw: str = ""


type Ask = Callable[[Question], Awaitable[Record]]
type Pay = Callable[[Question, str], Awaitable[Record]]  # the question, the id of its request


def kind_of(question: Question) -> Kind:
    if question.item.kind == "unanswerable":
        return "unanswerable"
    held = any(holds_answer(question.item, passage) for passage in question.passages)
    return "answerable" if held else "not found"


def is_right(question: Question, record: Record) -> bool:
    """The right sentence quoted, or the admission that the terms do not say."""
    if question.item.kind == "unanswerable":
        return record.outcome == "not_in_terms"
    return any(_same_place(question.item, citation) for citation in record.citations)


def _same_place(item: GoldenItem, citation: Citation) -> bool:
    """At least half of the shorter quote is a run of words that the other one has too."""
    if citation.document != item.document or item.quote is None:
        return False
    if item.variant and citation.variant and citation.variant != item.variant:
        return False
    ours, theirs = normalize(item.quote).split(), normalize(citation.text).split()
    run = SequenceMatcher(None, ours, theirs, autojunk=False).find_longest_match().size
    return 2 * run >= min(len(ours), len(theirs))


async def ask_model(
    model: AnswerModel, question: Question, titles: Mapping[str, str], request: str
) -> Record:
    """The reply is read to its end even when a check fails: the price comes last."""
    checked, call = CheckedReply(question.passages), Call()
    outcome: Outcome = "answered"
    checked_s: float | None = None
    raw, start = "", perf_counter()
    sent = messages(question.item.question, question.passages, titles)
    key = Settings().anthropic_api_key
    async with (
        asyncio.timeout(DEADLINE_S),
        aclosing(reply_pieces(model, sent, key, call)) as pieces,
    ):
        async for piece in pieces:
            raw += piece
            if outcome == "answered":
                outcome, new = _read(lambda piece=piece: checked.add(piece))
                if new and checked_s is None:
                    checked_s = perf_counter() - start
    whole_s = perf_counter() - start
    if outcome == "answered":
        outcome, _ = _read(checked.end)
    return Record(
        id=question.item.id,
        request=request,
        outcome=outcome,
        citations=checked.citations,
        answer=checked.answer,
        checked_s=checked_s,
        whole_s=whole_s,
        usd=call.usd,
        raw=raw,
    )


def _read[T](step: Callable[[], T]) -> tuple[Outcome, T | None]:
    try:
        return "answered", step()
    except NoAnswerError as error:
        return error.reason, None


def request_id(sent: object) -> str:
    return hashlib.sha256(json.dumps(sent, ensure_ascii=False).encode()).hexdigest()


def settings_of(model: AnswerModel) -> list[object]:
    return [model.name, model.effort, *([] if model.thinking else ["no thinking"])]


def records_file(model: AnswerModel, way: str = "") -> Path:
    parts = [model.name.split("/")[-1], model.effort, "" if model.thinking else "direct", way]
    return RECORDS / f"{'-'.join(part for part in parts if part)}.jsonl"


def known_records(file: Path) -> dict[str, Record]:
    if not file.exists():
        return {}
    lines = file.read_text(encoding="utf-8").splitlines()
    records = [Record.model_validate_json(line) for line in lines]
    return {record.request: record for record in records}


async def answers(name: str, questions: Sequence[Question], ask: Ask) -> list[Record]:
    """One question at a time; `ask` gives a kept record back at once."""
    records: list[Record] = []
    for number, question in enumerate(questions, start=1):
        records.append(await ask(question))
        if number % 20 == 0:
            print(f"{name}: {number} of {len(questions)}", file=sys.stderr, flush=True)
    return records


def kept(file: Path, sent: Callable[[Question], object], ask: Pay) -> Ask:
    """The same way of asking, which pays once for the same thing `sent`."""
    known = known_records(file)
    file.parent.mkdir(parents=True, exist_ok=True)

    async def ask_once(question: Question) -> Record:
        request = request_id(sent(question))
        if request not in known:
            known[request] = await ask(question, request)
            with file.open("a", encoding="utf-8") as lines:
                lines.write(known[request].model_dump_json() + "\n")
        return known[request]

    return ask_once


async def find_passages(items: list[GoldenItem], sources: list[Source]) -> list[Question]:
    """The five passages of every question, from the index of the service. They are kept until
    `make index` builds another one."""
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=QDRANT_TIMEOUT_S)
    chunks = TypeAdapter(dict[str, dict[str, list[Chunk]]])
    try:
        aliases = (await client.get_aliases()).aliases
        index = next(a.collection_name for a in aliases if a.alias_name == INDEX)
        saved = chunks.validate_json(PASSAGES.read_bytes()) if PASSAGES.exists() else {}
        found = saved.get(index, {})
        missing = [item for item in items if item.question not in found]
        if missing:
            search = TermsSearch(client, encoder(BGE_M3), lemmatizer(), reranker(BGE))
            for item in missing:
                scope = search_scope(item, sources)
                found[item.question] = await search.chunks(item.question, scope)
            search.close()
            PASSAGES.write_bytes(chunks.dump_json({index: found}))
        return [Question(item, found[item.question]) for item in items]
    finally:
        await client.close()


COLUMNS = [
    "Model", "right quote", "said that the terms do not say", "made-up quote",
    "first words, s (median, p95)", "whole answer, s (median, p95)", "USD per 1000 questions",
]  # fmt: skip
HEADER = (f"| {' | '.join(COLUMNS)} |", "|" + "---|" * len(COLUMNS))


def table_row(name: str, questions: Sequence[Question], records: Sequence[Record]) -> str:
    pairs = list(zip(questions, records, strict=True))

    def right(kind: Kind) -> str:
        of_kind = [is_right(q, r) for q, r in pairs if kind_of(q) == kind]
        return f"{sum(of_kind)} of {len(of_kind)}"

    def seconds(values: list[float]) -> str:
        return f"{median(values):.1f}, {p95(values):.1f}" if values else "none"

    answered = [r for r in records if r.outcome == "answered"]
    cells = [
        name,
        right("answerable"),
        right("unanswerable"),
        f"{sum(r.outcome == 'false_quote' for r in records)} of {len(records)}",
        seconds([r.checked_s for r in answered if r.checked_s is not None]),
        seconds([r.whole_s for r in answered]),
        f"{1000 * sum(r.usd for r in records) / len(records):.2f}",
    ]
    return f"| {' | '.join(cells)} |"


def step_line(
    name: str, questions: Sequence[Question], simpler: Sequence[Record], other: Sequence[Record]
) -> str:
    """Questions that are right on one side only. Those whose answer the search did not find are
    left out: there both an answer from another place and the admission can be right."""
    pairs = [
        (is_right(q, before), is_right(q, after))
        for q, before, after in zip(questions, simpler, other, strict=True)
        if kind_of(q) != "not found"
    ]
    gained = sum(after and not before for before, after in pairs)
    lost = sum(before and not after for before, after in pairs)
    return f"- {name}: {gained} gained, {lost} lost, p = {sign_test(gained, lost):.3f}"


async def load_questions(first: int | None = None) -> tuple[list[Question], dict[str, str]]:
    sources = load_sources(SOURCES)
    questions = await find_passages(load_golden(GOLDEN), sources)
    return questions[:first], {source.id: source.title for source in sources}


async def run_model(
    name: str, questions: list[Question], titles: Mapping[str, str]
) -> list[Record]:
    model = MODELS[name]

    def sent(question: Question) -> object:
        shown = messages(question.item.question, question.passages, titles)
        return [*settings_of(model), Reply.model_json_schema(), shown]

    async def ask(question: Question, request: str) -> Record:
        return await ask_model(model, question, titles, request)

    return await answers(name, questions, kept(records_file(model), sent, ask))


async def measure(first: int | None) -> str:
    questions, titles = await load_questions(first)
    of_models = await asyncio.gather(*(run_model(name, questions, titles) for name in MODELS))
    records = dict(zip(MODELS, of_models, strict=True))
    lines = [table_row(name, questions, of_model) for name, of_model in records.items()]
    steps = [step_line(name, questions, records[a], records[b]) for name, a, b in STEPS]
    return "\n".join([*HEADER, *lines, "", *steps])


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Compare the answering models.")
    parser.add_argument("--first", type=int, help="only this many questions")
    print(asyncio.run(measure(cast(int | None, parser.parse_args(argv).first))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
