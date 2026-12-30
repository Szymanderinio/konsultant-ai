"""The comparison on two questions: the searches, the rerankers and the clock are made by hand."""

import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Prefetch, QueryRequest

from konsultant_ai.corpus.blocks import Block
from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation import compare_search as module
from konsultant_ai.evaluation.compare import Benchmark, score
from konsultant_ai.evaluation.compare_search import (
    COLUMNS,
    HEADER,
    NO_RERANKER,
    Result,
    Row,
    Step,
    compare,
    main,
    of_a_few_words,
    p95,
    qdrant_searches,
    step_line,
    table_row,
)
from konsultant_ai.evaluation.golden import GoldenItem
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.index import by_meaning, by_words

RIGHT = Chunk("pzu-auto", "Kradzież zgłoś policji od razu.")
WRONG = [Chunk("pzu-auto", f"Zdanie numer {n}.") for n in range(8)]
SOURCES = [
    Source.model_validate({
        "id": doc_id, "scope": scope, "publisher": publisher, "title": "T",
        "url": "https://example.com/x.pdf", "sha256": "0" * 64, "pages": 1,
    })
    for doc_id, publisher, scope in (
        ("oc-ustawa", "Sejm RP", "oc"), ("pzu-auto", "PZU", "ac"), ("allianz-ac", "Allianz", "ac"),
    )
]  # fmt: skip
THEFT = GoldenItem(
    id="q001",
    lang="pl",
    kind="answerable",
    question="Ukradli mi auto, co teraz?",
    document="pzu-auto",
    page=1,
    quote="zgłoś policji od razu",
    answer="Zgłoś kradzież policji od razu.",
    insurer="PZU",
)
STATUTE = THEFT.model_copy(update={"id": "q002", "question": "Do kiedy?", "insurer": None})
END_OF_CONTRACT = THEFT.model_copy(update={"id": "q003", "question": "Kiedy koniec umowy?"})

type Find = Callable[[str, set[str]], Awaitable[list[Chunk]]]


class Clock:
    """Stands still until a search (half a second) or a reranker (a second per chunk) runs."""

    now: float = 0.0


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    clock = Clock()
    monkeypatch.setattr(module, "perf_counter", lambda: clock.now)
    return clock


def finds(*chunks: Chunk, clock: Clock | None = None) -> Find:
    async def find(_question: str, documents: set[str]) -> list[Chunk]:
        assert documents == {"oc-ustawa", "pzu-auto"}  # its insurer and the statute, not Allianz
        if clock:
            clock.now += 0.5
        return list(chunks)

    return find


async def test_each_search_is_scored_as_found_and_after_each_reranker(clock: Clock) -> None:
    read: list[tuple[str, int]] = []

    def points(question: str, texts: list[str]) -> list[float]:
        clock.now += len(texts)
        read.append((question, len(texts)))
        best = "Kradzież" if question == THEFT.question else "Zdanie"
        return [float(best in text) for text in texts]

    searches = {
        "seventh": finds(*WRONG[:6], RIGHT, clock=clock),
        "eighth": finds(*WRONG[1:], RIGHT, clock=clock),
        "missing": finds(*WRONG[:7], clock=clock),
    }
    results = await compare(
        [THEFT, END_OF_CONTRACT], SOURCES, searches, {"bge": points}, chosen="eighth"
    )

    assert {row: [r.score.reciprocal_rank for r in of_row] for row, of_row in results.items()} == {
        Row("seventh", NO_RERANKER): [0, 0],  # past the first five
        Row("eighth", NO_RERANKER): [0, 0],
        Row("missing", NO_RERANKER): [0, 0],
        Row("seventh", "bge"): [1, 0],  # the points of one question are not those of the next
        Row("eighth", "bge"): [1, 0],
        Row("missing", "bge"): [0, 0],  # a reranker orders the chunks of its own search
    }
    # What the reranker got stays visible, also when it put the right chunk past the first five.
    seen = {row: [r.score.in_candidates for r in of_row] for row, of_row in results.items()}
    assert seen[Row("seventh", "bge")] == [1, 1]
    assert seen[Row("missing", "bge")] == [0, 0]
    # A chunk is read once: the eight of the chosen search, then the one that only others found.
    # The time of the eight counts everywhere.
    assert read == [(q.question, n) for q in (THEFT, END_OF_CONTRACT) for n in (8, 1)]
    assert {r.seconds for r in results[Row("eighth", NO_RERANKER)]} == {0.5}
    assert {r.seconds for name in searches for r in results[Row(name, "bge")]} == {8.5}


def test_a_table_row_has_the_statute_apart_and_what_the_reranker_got() -> None:
    results = [
        Result(score(THEFT, [WRONG[0], RIGHT]), 0.5),
        Result(score(STATUTE, [*WRONG[:6], RIGHT]), 1.25),  # seventh
    ]
    cells = "0.50 (1 of 2) | 0.25 | 0 of 1 | 1 of 1 | 2 of 2 | 1.25"
    assert table_row(Row("one", NO_RERANKER), results) == f"| one | none | {cells} |"
    assert COLUMNS == [
        "Search", "Reranker", "recall@5", "MRR@5", "OC statute", "AC, assistance",
        "in the first 20", "p95, s",
    ]  # fmt: skip


def test_p95_is_the_time_that_95_of_100_questions_do_not_pass() -> None:
    assert p95([float(n) for n in range(100, 0, -1)]) == 95
    assert p95([3.0, 1.0]) == 3


def test_a_step_counts_the_questions_that_only_one_side_finds() -> None:
    none, second, first = Row("none", "x"), Row("second", "x"), Row("first", "x")
    results = {
        row: [Result(score(item, chunks), 1.0) for item in (THEFT, STATUTE)]
        for row, chunks in {none: WRONG, second: [WRONG[0], RIGHT], first: [RIGHT]}.items()
    }
    assert step_line(Step("found", none, first), results) == (
        "- found: 2 questions gained, 0 lost, p = 0.500"
    )
    assert step_line(Step("back", first, none), results) == (
        "- back: 0 questions gained, 2 lost, p = 0.500"
    )
    # A better place among the first five is no gain: the model gets all five.
    assert step_line(Step("place", second, first), results) == (
        "- place: 0 questions gained, 0 lost, p = 1.000"
    )


def test_the_steps_are_those_of_decision_0017() -> None:
    bge, qwen = "bge-reranker-v2-m3", "Qwen3-Reranker-0.6B"
    sides = [(step.name, step.simpler, step.other) for step in module.STEPS]
    assert [(name, a.search, a.reranker, b.search, b.reranker) for name, a, b in sides] == [
        ("the bge reranker after the search by meaning", "by meaning", "none", "by meaning", bge),
        (
            "BM25 beside the meaning, with the bge reranker",
            "by meaning",
            bge,
            "+ BM25, dictionary forms",
            bge,
        ),
        (
            "dictionary forms instead of words as written",
            "+ BM25, words as written", bge, "+ BM25, dictionary forms", bge,
        ),
        (
            "DBSF instead of RRF",
            "+ BM25, dictionary forms", bge, "+ BM25, dictionary forms, DBSF", bge,
        ),
        ("Qwen3 instead of bge after the search by meaning", "by meaning", bge, "by meaning", qwen),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("short", "ids"), [(False, ["q100", "q101", "q102", "q103"]), (True, ["q101", "q103", "q102"])]
)
async def test_the_whole_run_asks_every_answerable_question_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, short: bool, ids: list[str]
) -> None:
    no_answer = GoldenItem(
        id="q004",
        lang="pl",
        kind="unanswerable",
        question="Ile kosztuje polisa?",
        answer="Tego nie ma w warunkach.",
    )
    items = [no_answer, *(THEFT.model_copy(update={"id": f"q{n}"}) for n in range(100, 104))]
    blocks = [Block("ROZDZIAŁ II PZU AUTO AC", True, 1), Block(RIGHT.text, False, 1)]
    phrases = tmp_path / "short.jsonl"
    phrases.write_text("".join(f'{{"id": "q{n}", "phrase": "auto"}}\n' for n in (101, 103, 102)))
    indexed: list[Chunk] = []
    asked: set[str] = set()

    @asynccontextmanager
    async def searches(
        _client: object, chunks: list[Chunk], _encode: object, _lemmatize: object
    ) -> AsyncGenerator[dict[str, Find]]:
        indexed.extend(chunks)

        async def find(question: str, _documents: set[str]) -> list[Chunk]:
            asked.add(question)
            return chunks

        yield {module.CHOSEN: find}

    def count(text: str) -> int:
        return len(text.split())

    def points(_question: str, texts: list[str]) -> list[float]:
        return [0.0] * len(texts)

    def always(value: object) -> Callable[..., object]:
        def give(*_args: object, **_kwargs: object) -> object:
            return value

        return give

    async def close() -> None: ...

    benchmark = Benchmark(SOURCES, {"pzu-auto": blocks}, items)
    fakes: dict[str, object] = {
        "SHORT_QUERIES": phrases,
        "load_benchmark": always(benchmark),
        "token_counter": always(count),
        "encoder": always(None),
        "lemmatizer": always(None),
        "reranker": always(points),
        "AsyncQdrantClient": always(SimpleNamespace(close=close)),
        "qdrant_searches": searches,
    }
    for name, fake in fakes.items():
        monkeypatch.setattr(module, name, fake)

    results = await module.measure(None, short)

    of_row = results[Row(module.CHOSEN, NO_RERANKER)]
    assert [r.score.item.id for r in of_row] == ids  # the warm-up questions are not among them
    assert asked == {"auto" if short else THEFT.question}
    assert [chunk.variant for chunk in indexed] == ["ROZDZIAŁ II PZU AUTO AC"]


class FakeQdrant:
    """Keeps what it was given and asked; every list is full of the same chunk."""

    def __init__(self) -> None:
        self.collections: dict[str, list[object]] = {}
        self.lists: list[list[Prefetch]] = []

    async def collection_exists(self, name: str) -> bool:
        return name in self.collections

    async def create_collection(self, name: str, **_: object) -> None:
        self.collections[name] = []

    async def create_payload_index(self, *_: object) -> None: ...

    async def delete_collection(self, name: str) -> None:
        self.collections.pop(name, None)

    async def upsert(self, name: str, points: list[object], **_: object) -> None:
        self.collections[name] += points

    async def query_points(
        self, _name: str, prefetch: list[Prefetch], limit: int, **_: object
    ) -> SimpleNamespace:
        self.lists.append(prefetch)
        return self._found(limit)

    async def query_batch_points(
        self, _name: str, requests: list[QueryRequest]
    ) -> list[SimpleNamespace]:
        asked = [
            Prefetch(query=r.query, using=r.using, filter=r.filter, limit=r.limit) for r in requests
        ]
        self.lists.append(asked)
        return [self._found(r.limit or 0) for r in requests]

    def _found(self, limit: int) -> SimpleNamespace:
        payload: dict[str, object] = {"document": "", "text": "", "variant": "", "pages": []}
        payload["title"] = 0
        payload["items"] = []
        points = [SimpleNamespace(id=n, score=-n, payload=payload) for n in range(limit)]
        return SimpleNamespace(points=points)


async def test_every_search_asks_for_20_chunks_of_its_documents_and_leaves_no_collection() -> None:
    qdrant = FakeQdrant()
    chunks = [Chunk("pzu-auto", f"kradzieży {n}") for n in range(130)]  # more than two batches
    chunks.append(Chunk("allianz-ac", "kradzieży"))

    async def ask_everything() -> None:
        async with qdrant_searches(
            cast(AsyncQdrantClient, cast(object, qdrant)),
            chunks,
            lambda texts: [[1.0]] * len(texts),
            lambda texts: [["LEMMA"] for _ in texts],
        ) as searches:
            assert [len(points) for points in qdrant.collections.values()] == [131, 131]
            for find in searches.values():
                assert len(await find("Kradzieży?", {"pzu-auto"})) == 20
            raise RuntimeError("the run was stopped")

    with pytest.raises(RuntimeError, match="stopped"):
        await ask_everything()

    meaning = by_meaning([1.0], {"pzu-auto"}, 50)
    written, lemma = (by_words([word], {"pzu-auto"}, 50) for word in ("kradzieży", "lemma"))
    assert qdrant.lists == [
        [meaning], [meaning, written], [meaning, lemma], [meaning, lemma],
    ]  # fmt: skip
    assert qdrant.collections == {}


def test_only_the_whole_run_writes_its_table_and_the_place_of_every_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_measure(_first: int | None, _short: bool) -> dict[Row, list[Result]]:
        rows = {row for step in module.STEPS for row in (step.simpler, step.other)}
        return {row: [Result(score(THEFT, [WRONG[0], RIGHT]), 1.5)] for row in rows}

    # "make compare-search" can be the first one to write to data/cache.
    page, places = tmp_path / "measurements.md", tmp_path / "cache" / "places.json"
    before = f"{module.START}\n\nold\n\n{module.END}\n"
    page.write_text(before)
    monkeypatch.setattr(module, "MEASUREMENTS", page)
    monkeypatch.setattr(module, "BY_QUESTION", places)
    monkeypatch.setattr(module, "measure", fake_measure)

    assert main(["--first", "5"]) == main(["--short"]) == 0
    assert (page.read_text(), places.exists()) == (before, False)
    capsys.readouterr()

    assert main([]) == 0
    table = capsys.readouterr().out.strip()
    assert table.splitlines()[2:4] == list(HEADER)
    assert page.read_text() == f"{module.START}\n\n{table}\n\n{module.END}\n"
    saved = cast(dict[str, dict[str, list[float]]], json.loads(places.read_text()))
    assert saved["by meaning | none"] == {"q001": [0.5, 1.5]}


def test_a_short_query_replaces_the_question_and_keeps_its_answer() -> None:
    lines = '{"id": "q002", "phrase": "termin umowy"}\n'
    [item] = of_a_few_words([THEFT, STATUTE], lines)
    assert item == STATUTE.model_copy(update={"question": "termin umowy"})


def test_a_short_query_for_an_unknown_question_is_an_error() -> None:
    with pytest.raises(KeyError):
        of_a_few_words([THEFT], '{"id": "q999", "phrase": "termin umowy"}\n')


@pytest.mark.parametrize("number", ["0", "-5"])
def test_the_number_of_questions_is_at_least_one(
    number: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main([f"--first={number}"])
    assert "is not at least 1" in capsys.readouterr().err
