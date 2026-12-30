"""Compare the answering models on the golden set, for docs/measurements.md.

    make compare-answers            # writes the table
    make compare-answers FIRST=5    # a quick look, only printed

Every question goes to every model the way the service asks it: the five passages of its search, its
prompt, its check of the reply (decision 0019). The local backup is slow, so it gets every fifth
question. Needs `make index`, the Claude key and Ollama. Every answer is kept in
`data/cache/answers/`, and a second run asks only what has changed.
"""

import argparse
import asyncio
import hashlib
import json
import re
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
from functools import partial
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import ClassVar, Literal, Protocol, cast

from pydantic import BaseModel, ConfigDict, TypeAdapter
from qdrant_client import AsyncQdrantClient

from konsultant_ai.answering.gateway import (
    ANSWERS_WITH,
    BIELIK,
    HAIKU,
    SONNET,
    AnswerModel,
    Call,
    reply_pieces,
)
from konsultant_ai.answering.prompt import Message, messages
from konsultant_ai.answering.reply import CheckedReply, Citation, NoAnswerError, Reply
from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import ROOT, SOURCES
from konsultant_ai.corpus.sources import Source, load_sources
from konsultant_ai.evaluation.batch import BatchError, finished
from konsultant_ai.evaluation.compare import MEASUREMENTS, holds_answer, put_table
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
SEARCH_CODE = ROOT / "src" / "konsultant_ai" / "retrieval"
RECORDS = ROOT / "data" / "cache" / "answers"
DEADLINE_S = 60

AT_ONCE = 4  # questions to one Claude model; one by one is no faster (decision 0019)
CLAUDE = {"Claude Haiku 5.5": HAIKU, "Claude Sonnet 5.6": SONNET}
CHOSEN = next(name for name, model in CLAUDE.items() if model is ANSWERS_WITH)
BACKUP = "Bielik 7B, on a laptop"
EVERY = 5  # the backup answers every fifth question
START, END = "<!-- make compare-answers: start -->", "<!-- make compare-answers: end -->"

type Kind = Literal["answerable", "unanswerable", "not found"]
# "false_quote" is only in the kept answers of `experiments/copied.py`.
type Outcome = Literal["answered", "not_in_terms", "disputed", "broken", "false_quote"]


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
    whole_s: float  # 0 in a batch, where nobody waits for it
    usd: float
    raw: str = ""


type Ask = Callable[[Question], Awaitable[Record]]
type Pay = Callable[[Question, str], Awaitable[Record]]  # the question, the id of its request


def kind_of(question: Question) -> Kind:
    if question.item.kind == "unanswerable":
        return "unanswerable"
    held = any(holds_answer(question.item, passage) for passage in question.passages)
    return "answerable" if held else "not found"


def is_good(question: Question, record: Record) -> bool:
    """The right sentence quoted when the passages hold it, no answer when they do not. Where the
    search did not find the answer, "I do not find it" is the only right thing to say."""
    if kind_of(question) != "answerable":
        return _silent(record)
    return record.outcome == "answered" and any(
        _same_place(question.item, citation) for citation in record.citations
    )


def _broke_off(record: Record) -> bool:
    """The customer reads the beginning of an answer, and then that it failed."""
    return record.outcome == "broken" and bool(record.answer)


def _silent(record: Record) -> bool:
    return record.outcome != "answered" and not _broke_off(record)


def _same_place(item: GoldenItem, citation: Citation) -> bool:
    """At least half of the shorter quote is a run of words that the other one has too."""
    if citation.document != item.document or item.quote is None:
        return False
    if item.variant and citation.variant and citation.variant != item.variant:
        return False
    ours, theirs = normalize(item.quote).split(), normalize(citation.text).split()
    run = SequenceMatcher(None, ours, theirs, autojunk=False).find_longest_match().size
    return 2 * run >= min(len(ours), len(theirs))


class Checked(Protocol):
    citations: list[Citation]
    answer: str

    def add(self, piece: str) -> str: ...

    def end(self) -> None: ...


async def ask_model(
    model: AnswerModel,
    question: Question,
    sent: Sequence[Message],
    checked: Checked,
    request: str,
    shape: type[BaseModel] = Reply,
) -> Record:
    """The reply is read to its end even when a check fails: the price comes last."""
    call = Call()
    outcome: Outcome = "answered"
    checked_s: float | None = None
    raw, start = "", perf_counter()
    key = None if model.api_base else Settings().anthropic_api_key
    async with (
        asyncio.timeout(DEADLINE_S),
        aclosing(reply_pieces(model, sent, key, call, shape)) as pieces,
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
    """What the reply depends on. The limit of tokens is a part only where it is low enough to cut
    a reply short, in the local model."""
    local = [] if model.context is None else [model.context, model.max_tokens]
    local += [] if model.temperature is None else [f"temperature {model.temperature}"]
    return [model.name, model.effort, *([] if model.thinking else ["no thinking"]), *local]


def records_file(model: AnswerModel, way: str) -> Path:
    name = model.name.split("/")[-1].split(":")[0]
    parts = [name, model.effort, "" if model.thinking else "direct", way]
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
    `make index` builds another one or the code of the search changes."""
    client = AsyncQdrantClient(url=Settings().qdrant_url, timeout=QDRANT_TIMEOUT_S)
    chunks = TypeAdapter(dict[str, dict[str, list[Chunk]]])
    try:
        aliases = (await client.get_aliases()).aliases
        index = next(a.collection_name for a in aliases if a.alias_name == INDEX)
        saved = chunks.validate_json(PASSAGES.read_bytes()) if PASSAGES.exists() else {}
        code = b"".join(file.read_bytes() for file in sorted(SEARCH_CODE.glob("*.py")))
        key = f"{index} {hashlib.sha256(code).hexdigest()}"
        found = saved.get(key, {})
        missing = [item for item in items if item.question not in found]
        if missing:
            search = TermsSearch(client, encoder(BGE_M3), lemmatizer(), reranker(BGE))
            for item in missing:
                scope = search_scope(item, sources)
                found[item.question] = await search.chunks(item.question, scope)
            search.close()
            PASSAGES.write_bytes(chunks.dump_json({key: found}))
        return [Question(item, found[item.question]) for item in items]
    finally:
        await client.close()


COLUMNS = [
    "Model", "good", "right quote", "answered without a basis",
    "first words, s (median, p95)", "whole answer, s (median, p95)", "USD per 1000 questions",
]  # fmt: skip
HEADER = (f"| {' | '.join(COLUMNS)} |", "|" + "---|" * len(COLUMNS))


def table_row(name: str, questions: Sequence[Question], records: Sequence[Record]) -> str:
    pairs = list(zip(questions, records, strict=True))
    held = [is_good(q, r) for q, r in pairs if kind_of(q) == "answerable"]
    others = [is_good(q, r) for q, r in pairs if kind_of(q) != "answerable"]

    def seconds(values: list[float]) -> str:
        return f"{median(values):.1f}, {p95(values):.1f}" if values else "none"

    answered = [r for r in records if r.outcome == "answered"]
    cells = [
        name,
        f"{sum(held) + sum(others)} of {len(records)}",
        f"{sum(held)} of {len(held)}",
        f"{others.count(False)} of {len(others)}",
        seconds([r.checked_s for r in answered if r.checked_s is not None]),
        seconds([r.whole_s for r in answered]),
        f"{1000 * sum(r.usd for r in records) / len(records):.2f}",
    ]
    return f"| {' | '.join(cells)} |"


def step_line(
    name: str, questions: Sequence[Question], simpler: Sequence[Record], other: Sequence[Record]
) -> str:
    """Questions that are good on one side only."""
    pairs = [
        (is_good(q, before), is_good(q, after))
        for q, before, after in zip(questions, simpler, other, strict=True)
    ]
    gained = sum(after and not before for before, after in pairs)
    lost = sum(before and not after for before, after in pairs)
    return f"- {name}: {gained} questions gained, {lost} lost, p = {sign_test(gained, lost):.3f}"


_FORMAL = re.compile(r"\b(Pan|Pana|Panu|Panem|Pani|Panią|Państwo|Państwa|Państwu)\b")


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
LONG = 30


def formal(questions: Sequence[Question], records: Sequence[Record]) -> str:
    """Polish answers that say "Pan" or "Pani"; the spec wants "ty"."""
    polish = [
        record.answer
        for question, record in zip(questions, records, strict=True)
        if question.item.lang == "pl" and record.outcome == "answered"
    ]
    return f"{sum(bool(_FORMAL.search(answer)) for answer in polish)} of {len(polish)}"


def long_sentence(records: Sequence[Record]) -> str:
    """Answers with a sentence over `LONG` words; the spec wants short ones."""
    said = [_SENTENCE_END.split(r.answer) for r in records if r.outcome == "answered"]
    long = [any(len(sentence.split()) > LONG for sentence in answer) for answer in said]
    return f"{sum(long)} of {len(long)}"


def split_line(name: str, questions: Sequence[Question], records: Sequence[Record]) -> str:
    """What the customers get, whoever is to blame: the search or the model."""
    pairs = list(zip(questions, records, strict=True))
    held = [(q, r) for q, r in pairs if q.item.kind == "answerable"]
    right = sum(kind_of(q) == "answerable" and is_good(q, r) for q, r in held)
    silent = sum(_silent(r) for _, r in held)
    broke_off = sum(_broke_off(r) for _, r in held)
    others = [_silent(r) for q, r in pairs if q.item.kind == "unanswerable"]
    return (
        f"- {name}: of {len(held)} questions that the terms answer, {right} answered from the "
        f"right sentence, {len(held) - right - silent - broke_off} from another, {silent} without "
        f"an answer, {broke_off} broke off; of {len(others)} that they do not answer, "
        f"{sum(others)} without an answer"
    )


def not_good(questions: Sequence[Question], records: Sequence[Record]) -> list[str]:
    """To be read one by one: the mark looks at the quote, a person looks at the answer."""
    return [
        "\n".join(
            [
                f"{q.item.id} ({kind_of(q)}, {r.outcome}) {q.item.question}",
                f"  right: {q.item.answer}",
                f"  given: {r.answer}",
            ]
        )
        for q, r in zip(questions, records, strict=True)
        if not is_good(q, r)
    ]


async def load_questions(first: int | None = None) -> tuple[list[Question], list[Source]]:
    sources = load_sources(SOURCES)
    return (await find_passages(load_golden(GOLDEN), sources))[:first], sources


def _sent(question: Question, sources: Sequence[Source]) -> list[Message]:
    titles = {source.id: source.title for source in sources}
    return messages(question.item.question, question.passages, titles)


def _identity(model: AnswerModel, sources: Sequence[Source], question: Question) -> object:
    return [*settings_of(model), Reply.model_json_schema(), _sent(question, sources)]


async def run_model(
    model: AnswerModel, questions: Sequence[Question], sources: Sequence[Source], at_once: int = 1
) -> list[Record]:
    """The model asked as the service asks it; the records in the order of the questions."""
    by_id = {source.id: source for source in sources}

    async def pay(question: Question, request: str) -> Record:
        checked = CheckedReply(question.passages, by_id)
        return await ask_model(model, question, _sent(question, sources), checked, request)

    ask = kept(records_file(model, "service"), partial(_identity, model, sources), pay)
    name = model.name.split("/")[-1]
    parts = [answers(name, questions[start::at_once], ask) for start in range(at_once)]
    given = {record.id: record for part in await asyncio.gather(*parts) for record in part}
    return [
        _checked_again(record, CheckedReply(question.passages, by_id))
        for question, record in ((question, given[question.item.id]) for question in questions)
    ]


async def run_batch(
    model: AnswerModel, questions: Sequence[Question], sources: Sequence[Source]
) -> list[Record]:
    """The same questions at half the price, without the seconds. The replies are kept apart from
    those of `run_model`, whose table needs the seconds."""
    by_id = {source.id: source for source in sources}
    file = records_file(model, "batch")
    known = known_records(file)
    requests = {q.item.id: request_id(_identity(model, sources, q)) for q in questions}
    new = {q.item.id: _sent(q, sources) for q in questions if requests[q.item.id] not in known}
    if new:
        key = Settings().anthropic_api_key
        if key is None:
            raise BatchError("no ANTHROPIC_API_KEY")
        done = await finished(model, new, Reply, key)
        with file.open("a", encoding="utf-8") as lines:
            for name, one in done.items():
                known[requests[name]] = Record(
                    id=name, request=requests[name], outcome="answered", citations=[], answer="",
                    checked_s=None, whole_s=0, usd=one.usd, raw=one.raw,
                )  # fmt: skip
                lines.write(known[requests[name]].model_dump_json() + "\n")
        if missing := sorted(new.keys() - done.keys()):  # the others are paid for and kept
            raise BatchError(f"no reply to {missing}: run it again, and only they are asked")
    return [
        _checked_again(known[requests[q.item.id]], CheckedReply(q.passages, by_id))
        for q in questions
    ]


def _checked_again(record: Record, checked: CheckedReply) -> Record:
    """A kept reply as the service would read it today: letter by letter, because a reply that
    breaks in the middle has shown its first words by then."""

    def read() -> None:
        for letter in record.raw:
            _ = checked.add(letter)
        checked.end()

    outcome, _ = _read(read)
    now = {"outcome": outcome, "citations": checked.citations, "answer": checked.answer}
    return record.model_copy(update=now)


def summary(
    questions: Sequence[Question],
    of_claude: Mapping[str, Sequence[Record]],
    backup: tuple[Sequence[Question], Sequence[Record]],
) -> list[str]:
    """Every further model is compared with the first one."""
    runs = {**{name: (questions, r) for name, r in of_claude.items()}, BACKUP: backup}
    (cheapest, simpler), *others = of_claude.items()
    said = ", ".join(f"{name} {formal(*run)}" for name, run in runs.items())
    long = ", ".join(f"{name} {long_sentence(run[1])}" for name, run in runs.items())
    return [
        *HEADER,
        *(table_row(name, *run) for name, run in runs.items()),
        "",
        *(split_line(name, *run) for name, run in runs.items()),
        *(step_line(f"{n} instead of {cheapest}", questions, simpler, r) for n, r in others),
        f'- "Pan" or "Pani" in the Polish answers: {said}',
        f"- a sentence over {LONG} words in the answers: {long}",
    ]


async def measure(first: int | None) -> tuple[str, list[str]]:
    """The text for docs/measurements.md, and the answers of the chosen model that are not good."""
    questions, sources = await load_questions(first)
    few = questions[::EVERY]
    backup, *others = await asyncio.gather(
        run_model(BIELIK, few, sources),
        *(run_model(model, questions, sources, AT_ONCE) for model in CLAUDE.values()),
    )
    of_claude = dict(zip(CLAUDE, others, strict=True))
    lines = summary(questions, of_claude, (few, backup))
    table = "\n".join([f"`make compare-answers`, {date.today().isoformat()}:", "", *lines])
    return table, not_good(questions, of_claude[CHOSEN])


async def measure_batch(first: int | None) -> list[str]:
    questions, sources = await load_questions(first)
    model = CLAUDE[CHOSEN]
    records = await run_batch(model, questions, sources)
    good = sum(is_good(q, r) for q, r in zip(questions, records, strict=True))
    usd = sum(record.usd for record in records)
    return [
        f"{CHOSEN} in a batch: good {good} of {len(records)}, {usd:.2f} USD",
        split_line(CHOSEN, questions, records),
        *not_good(questions, records),
    ]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Compare the answering models.")
    parser.add_argument("--first", type=int, help="only this many questions, and only print")
    parser.add_argument("--batch", action="store_true", help="half the price, no seconds, no table")
    given = parser.parse_args(argv)
    first = cast(int | None, given.first)
    if cast(bool, given.batch):
        print(*asyncio.run(measure_batch(first)), sep="\n")
        return 0
    table, wrong = asyncio.run(measure(first))
    print(table, "", f"{CHOSEN}, not good:", *wrong, sep="\n")
    if first is None:
        page = MEASUREMENTS.read_text(encoding="utf-8")
        MEASUREMENTS.write_text(put_table(page, table, START, END), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
