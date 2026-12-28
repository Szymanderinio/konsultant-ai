"""The comparison on two questions: the searches, the rerankers and the clock are made by hand."""

import json
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import cast

import pytest

from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation import compare_search as module
from konsultant_ai.evaluation.compare import score
from konsultant_ai.evaluation.compare_search import (
    COLUMNS,
    NO_RERANKER,
    Result,
    Row,
    Step,
    compare,
    main,
    of_a_few_words,
    p95,
    step_line,
    table_row,
)
from konsultant_ai.evaluation.golden import GoldenItem
from konsultant_ai.retrieval.chunking import Chunk

RIGHT = Chunk("pzu-auto", "Kradzież zgłoś policji od razu.")
WRONG = [Chunk("pzu-auto", f"Zdanie numer {n}.") for n in range(6)]
SOURCES = [
    Source.model_validate({
        "id": doc_id, "scope": scope, "publisher": publisher, "title": "T",
        "url": "https://example.com/x.pdf", "sha256": "0" * 64, "pages": 1,
    })
    for doc_id, publisher, scope in (("oc-ustawa", "Sejm RP", "oc"), ("pzu-auto", "PZU", "ac"))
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

type Find = Callable[[str, set[str]], Awaitable[list[Chunk]]]


def finds(*chunks: Chunk) -> Find:
    async def find(question: str, documents: set[str]) -> list[Chunk]:
        everything = {"oc-ustawa", "pzu-auto"}
        assert (question, documents) in [
            (THEFT.question, everything),  # PZU and the statute, which is for everybody
            (STATUTE.question, everything),
        ]
        return list(chunks)

    return find


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every look at the clock is one second later than the one before."""

    def seconds() -> Iterator[float]:
        now = 0.0
        while True:
            yield now
            now += 1

    ticks = seconds()
    monkeypatch.setattr(module, "perf_counter", lambda: next(ticks))


@pytest.mark.usefixtures("clock")
async def test_each_search_is_scored_as_found_and_after_each_reranker() -> None:
    read: list[list[str]] = []

    def points(_question: str, texts: list[str]) -> list[float]:
        read.append(texts)
        return [float(text == RIGHT.text) for text in texts]

    searches = {"one": finds(*WRONG, RIGHT), "two": finds(RIGHT, WRONG[0])}
    results = await compare([THEFT], SOURCES, searches, {"bge": points})

    places = {row: result.score.reciprocal_rank for row, [result] in results.items()}
    assert places == {
        Row("one", NO_RERANKER): 0,  # seventh: past the first five
        Row("two", NO_RERANKER): 1,
        Row("one", "bge"): 1,
        Row("two", "bge"): 1,
    }
    # The chunks of "two" were read with those of "one": a pair gets its points once.
    assert read == [[*(chunk.text for chunk in WRONG), RIGHT.text]]
    # What the reranker got stays visible: seventh is still among the chunks found.
    assert results[Row("one", NO_RERANKER)][0].score.in_candidates == 1


@pytest.mark.usefixtures("clock")
async def test_the_time_of_the_reranker_is_that_of_the_first_search_which_reads_every_chunk() -> (
    None
):
    searches = {"one": finds(*WRONG), "two": finds(*WRONG)}
    results = await compare(
        [THEFT], SOURCES, searches, {"bge": lambda _q, texts: [0.0] * len(texts)}
    )
    # One second for the search, one for the reranker. "two" reads nothing new, and still pays.
    assert {row: result.seconds for row, [result] in results.items()} == {
        Row("one", NO_RERANKER): 1,
        Row("two", NO_RERANKER): 1,
        Row("one", "bge"): 2,
        Row("two", "bge"): 2,
    }


async def test_a_table_row_has_the_statute_apart_and_the_slowest_five_in_a_hundred_left_out() -> (
    None
):
    searches = {"one": finds(WRONG[0], RIGHT)}
    results = await compare([THEFT, STATUTE], SOURCES, searches, {})
    row = Row("one", NO_RERANKER)
    timed = [
        Result(result.score, seconds)
        for result, seconds in zip(results[row], (0.5, 1.25), strict=True)
    ]
    cells = "1.00 (2 of 2) | 0.50 | 1 of 1 | 1 of 1 | 2 of 2 | 1.25"
    assert table_row(row, timed) == f"| one | none | {cells} |"
    assert COLUMNS == [
        "Search", "Reranker", "recall@5", "MRR@5", "OC statute", "AC, assistance",
        "in the first 20", "p95, s",
    ]  # fmt: skip


def test_p95_is_the_time_that_95_of_100_questions_do_not_pass() -> None:
    assert p95([float(n) for n in range(100, 0, -1)]) == 95
    assert p95([3.0, 1.0]) == 3


async def test_a_step_counts_the_questions_that_only_one_side_finds() -> None:
    searches = {"one": finds(*WRONG), "two": finds(RIGHT)}
    results = await compare([THEFT, STATUTE], SOURCES, searches, {})
    one, two = Row("one", NO_RERANKER), Row("two", NO_RERANKER)
    assert step_line(Step("two instead of one", one, two), results) == (
        "- two instead of one: 2 questions gained, 0 lost, p = 0.500"
    )
    assert step_line(Step("back", two, one), results) == (
        "- back: 0 questions gained, 2 lost, p = 0.500"
    )


def test_every_step_compares_rows_that_the_table_has() -> None:
    rows = {
        Row(search, model)
        for search in module.SEARCHES
        for model in (NO_RERANKER, *module.RERANKER_NAMES)
    }
    assert {row for step in module.STEPS for row in (step.simpler, step.other)} <= rows
    assert all(step.simpler != step.other for step in module.STEPS)


def test_only_the_whole_run_writes_the_readme_and_the_place_of_every_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def fake_measure(_first: int | None, _short: bool) -> dict[Row, list[Result]]:
        rows = {row for step in module.STEPS for row in (step.simpler, step.other)}
        return {row: [Result(score(THEFT, [WRONG[0], RIGHT]), 1.5)] for row in rows}

    readme, places = tmp_path / "README.md", tmp_path / "places.json"
    before = f"{module.START}\n\nold\n\n{module.END}\n"
    readme.write_text(before)
    monkeypatch.setattr(module, "README", readme)
    monkeypatch.setattr(module, "BY_QUESTION", places)
    monkeypatch.setattr(module, "measure", fake_measure)

    assert main(["--first", "5"]) == main(["--short"]) == 0
    assert (readme.read_text(), places.exists()) == (before, False)
    capsys.readouterr()

    assert main([]) == 0
    table = capsys.readouterr().out.strip()
    assert readme.read_text() == f"{module.START}\n\n{table}\n\n{module.END}\n"
    saved = cast(dict[str, dict[str, list[float]]], json.loads(places.read_text()))
    assert saved["by meaning | none"] == {"q001": [0.5, 1.5]}


def test_a_short_query_replaces_the_question_and_keeps_its_answer() -> None:
    lines = '{"id": "q002", "phrase": "termin umowy"}\n'
    [item] = of_a_few_words([THEFT, STATUTE], lines)
    assert item == STATUTE.model_copy(update={"question": "termin umowy"})


def test_a_short_query_for_an_unknown_question_is_an_error() -> None:
    with pytest.raises(KeyError):
        of_a_few_words([THEFT], '{"id": "q999", "phrase": "termin umowy"}\n')
