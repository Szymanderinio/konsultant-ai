"""The marks and the summary of `make compare-answers`, on answers written by hand."""

import asyncio
from collections.abc import AsyncGenerator, Callable, Mapping
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from konsultant_ai.answering.gateway import BIELIK, HAIKU, SONNET, AnswerModel, Call
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Citation, Reply
from konsultant_ai.corpus.sources import Disputed, Source
from konsultant_ai.evaluation import compare_answers as comparison
from konsultant_ai.evaluation.batch import BatchError, Finished
from konsultant_ai.evaluation.compare_answers import (
    HEADER,
    Outcome,
    Question,
    Record,
    find_passages,
    formal,
    is_good,
    kind_of,
    known_records,
    long_sentence,
    measure,
    measure_batch,
    not_good,
    records_file,
    run_batch,
    run_model,
    settings_of,
    split_line,
    step_line,
    summary,
    table_row,
)
from konsultant_ai.evaluation.golden import GoldenItem
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.terms import INDEX

QUOTE = "Masz siedem dni na zgłoszenie szkody od dnia zdarzenia."
TERMS = Chunk("oc", f"Składka jest płatna z góry. {QUOTE}", "", ((0, 3),))
OTHER = Chunk("oc", "Składka jest płatna z góry.", "", ((0, 3),))
ANSWERABLE = GoldenItem(
    id="q001",
    lang="pl",
    kind="answerable",
    question="Ile mam dni?",
    document="oc",
    page=3,
    quote=QUOTE,
    answer="Masz siedem dni.",
)
UNANSWERABLE = GoldenItem(
    id="q002",
    lang="pl",
    kind="unanswerable",
    question="Jaki jest numer konta?",
    answer="Dokumenty nie podają.",
)
FOUND = Question(ANSWERABLE, [OTHER, TERMS])
MISSED = Question(ANSWERABLE, [OTHER])
NOT_THERE = Question(UNANSWERABLE, [OTHER])


def record(
    outcome: Outcome = "answered",
    quote: str = QUOTE,
    document: str = "oc",
    checked_s: float | None = 1.0,
    whole_s: float = 1.5,
    answer: str = "Masz siedem dni.",
    variant: str = "",
) -> Record:
    """`broken` with an answer: it broke off after its first words."""
    cited = [Citation(document, variant, 3, quote)] if outcome in ("answered", "broken") else []
    return Record(
        id="q001",
        request="r",
        outcome=outcome,
        citations=cited,
        answer=answer,
        checked_s=checked_s,
        whole_s=whole_s,
        usd=0.001,
    )


OF_MAX = Question(ANSWERABLE.model_copy(update={"variant": "Max"}), [TERMS])
STATUTE = Source(
    id="oc",
    scope="oc",
    publisher="Sejm",
    title="Ustawa",
    url="https://example.com",
    sha256="0" * 64,
    pages=9,
)


def test_a_question_is_told_apart_by_what_its_passages_hold() -> None:
    assert [kind_of(q) for q in (FOUND, MISSED, NOT_THERE)] == [
        "answerable",
        "not found",
        "unanswerable",
    ]


@pytest.mark.parametrize(
    ("question", "given", "good"),
    [
        (FOUND, record(), True),
        (FOUND, record(quote="na zgłoszenie szkody od dnia zdarzenia."), True),  # a part of it
        (FOUND, record(quote="Składka jest płatna z góry."), False),  # true, but another sentence
        (FOUND, record(document="ac"), False),
        (
            FOUND,
            record(quote=QUOTE.replace("zgłoszenie", "zgło\u00adszenie\n")),
            True,
        ),  # from a PDF
        (FOUND, record(quote="Masz siedem lat ochrony."), True),  # two words of four
        (FOUND, record(quote="Masz siedem lat pełnej ochrony."), False),  # two of five
        (OF_MAX, record(variant="Max"), True),
        (OF_MAX, record(variant="Mini"), False),
        (OF_MAX, record(), True),  # the passage belongs to every variant
        (FOUND, record("not_in_terms"), False),
        (FOUND, record("disputed"), False),
        (FOUND, record("broken"), False),
        (FOUND, record("broken", answer=""), False),
        (NOT_THERE, record("not_in_terms"), True),
        (NOT_THERE, record("disputed"), True),
        (NOT_THERE, record("broken", answer=""), True),  # the customer reads no answer
        (NOT_THERE, record("broken"), False),  # and here the beginning of one
        (NOT_THERE, record(), False),
        (MISSED, record("not_in_terms"), True),
        (MISSED, record(quote="Składka jest płatna z góry."), False),
    ],
)
def test_good_is_the_right_quote_or_no_answer_when_the_passages_do_not_hold_it(
    question: Question, given: Record, good: bool
) -> None:
    assert is_good(question, given) is good


def test_the_row_counts_quotes_and_answers_without_a_basis_apart() -> None:
    questions = [FOUND, FOUND, NOT_THERE, MISSED, NOT_THERE, NOT_THERE]
    records = [
        record(whole_s=2.0),
        record("not_in_terms", checked_s=None),
        record("not_in_terms", checked_s=None),
        record(checked_s=3.0, whole_s=4.0),
        record(checked_s=3.0, whole_s=4.0),
        record("broken", checked_s=9.0, whole_s=9.0, answer=""),
    ]
    titles = [title.strip() for title in HEADER[0].strip("|").split("|")]
    cells = [cell.strip() for cell in table_row("haiku", questions, records).strip("|").split("|")]
    assert dict(zip(titles, cells, strict=True)) == {
        "Model": "haiku",
        "good": "3 of 6",
        "right quote": "1 of 2",
        "answered without a basis": "2 of 4",
        "first words, s (median, p95)": "3.0, 3.0",
        "whole answer, s (median, p95)": "4.0, 4.0",
        "USD per 1000 questions": "1.00",
    }


def test_five_of_a_hundred_answers_are_slower_than_the_p95() -> None:
    records = [record(whole_s=float(n)) for n in range(1, 101)]
    assert "| 50.5, 95.0 |" in table_row("haiku", [FOUND] * 100, records)


def test_a_step_counts_the_questions_that_are_good_on_one_side_only() -> None:
    questions = [FOUND, FOUND, NOT_THERE, MISSED, FOUND]
    simpler = [record("not_in_terms"), record(), record(), record("not_in_terms"), record("broken")]
    other = [record(), record(), record("not_in_terms"), record(), record()]
    assert step_line("a", questions, simpler, other) == (
        "- a: 3 questions gained, 1 lost, p = 0.625"
    )


def test_the_formal_address_is_counted_in_the_polish_answers_only() -> None:
    english = Question(ANSWERABLE.model_copy(update={"lang": "en"}), [TERMS])
    said = [
        (FOUND, "Ma Pan siedem dni."),
        (FOUND, "Dostanie Pan/Pani auto."),
        (FOUND, "Masz siedem dni. Panuje mróz."),
        (english, "Pan is not a word of ours."),
        (FOUND, ""),
    ]
    questions = [question for question, _ in said]
    records = [record(answer=answer) for _, answer in said[:-1]] + [record("not_in_terms")]
    assert formal(questions, records) == "2 of 3"


def test_an_answer_with_one_long_sentence_is_counted() -> None:
    long = " ".join(["słowo"] * 31) + "."
    given = [
        record(answer=f"Tak. {long}"),
        record(answer=long.replace("słowo ", "", 1)),
        record("not_in_terms", answer=long),
    ]
    assert long_sentence(given) == "1 of 2"


def test_the_split_counts_what_the_terms_answer_apart_from_what_the_search_found() -> None:
    questions = [FOUND, FOUND, FOUND, MISSED, MISSED, FOUND, NOT_THERE, NOT_THERE]
    records = [
        record(),
        record("not_in_terms"),
        record(quote="Składka jest płatna z góry."),
        record("not_in_terms"),
        record(quote="Składka jest płatna z góry."),
        record("broken"),
        record("not_in_terms"),
        record(),
    ]
    assert split_line("haiku", questions, records) == (
        "- haiku: of 6 questions that the terms answer, 1 answered from the right sentence, "
        "2 from another, 2 without an answer, 1 broke off; of 2 that they do not answer, "
        "1 without an answer"
    )


def test_every_further_model_is_compared_with_the_first() -> None:
    questions = [FOUND, NOT_THERE]
    good, bad = [record(), record("not_in_terms")], [record(), record()]
    few = (questions[:1], good[:1])
    lines = summary(questions, {"A": bad, "B": good, "C": bad}, few)
    assert [line for line in lines if "instead of" in line] == [
        "- B instead of A: 1 questions gained, 0 lost, p = 1.000",
        "- C instead of A: 0 questions gained, 0 lost, p = 1.000",
    ]
    counts = "A 0 of 2, B 0 of 1, C 0 of 2, Bielik 7B, on a laptop 0 of 1"
    assert lines[-2:] == [
        f'- "Pan" or "Pani" in the Polish answers: {counts}',
        f"- a sentence over 30 words in the answers: {counts}",
    ]


def test_a_wrong_answer_is_listed_next_to_the_right_one() -> None:
    lines = not_good([FOUND, FOUND], [record(), record(quote="Składka jest płatna z góry.")])
    assert len(lines) == 1
    assert all(part in lines[0] for part in ("q001", "Ile mam dni?", "Masz siedem dni."))


def test_a_paid_answer_is_used_again_only_for_the_same_request(tmp_path: Path) -> None:
    file = tmp_path / "run.jsonl"
    file.write_text(record().model_dump_json() + "\n", encoding="utf-8")
    assert list(known_records(file)) == ["r"]
    assert known_records(tmp_path / "none.jsonl") == {}


def test_a_changed_setting_of_the_local_model_asks_it_again() -> None:
    changed = [
        replace(BIELIK, max_tokens=60),
        replace(BIELIK, context=2048),
        replace(BIELIK, temperature=0),
    ]
    assert len({str(settings_of(model)) for model in [BIELIK, *changed]}) == 4


async def test_four_at_once_come_back_in_the_order_of_the_questions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    running, most, numbers = 0, 0, list[int]()

    async def reply(_model: object, sent: list[Message], *_: object) -> AsyncGenerator[str]:
        nonlocal running, most
        running, most = running + 1, max(most, running + 1)
        number = int(sent[-1]["content"].split("Pytanie ")[1].split("?")[0])
        await asyncio.sleep(0.01 * (9 - number))  # the last question is the fastest
        numbers.append(number)
        yield f'{{"sentences":[1],"answer":"{number}"}}'
        running -= 1

    monkeypatch.setattr(comparison, "reply_pieces", reply)
    monkeypatch.setattr(comparison, "RECORDS", tmp_path)
    asked = [
        Question(
            ANSWERABLE.model_copy(update={"id": f"q{n}", "question": f"Pytanie {n}?"}), [TERMS]
        )
        for n in range(9)
    ]
    model = AnswerModel("local/model", 5, api_base="http://127.0.0.1:1")
    given = await run_model(model, asked, [STATUTE], at_once=4)
    assert [record.answer for record in given] == [str(n) for n in range(9)]
    assert (most, sorted(numbers)) == (4, list(range(9)))


async def test_disputed_terms_give_no_answer_here_either(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def reply(*_: object) -> AsyncGenerator[str]:
        yield '{"sentences":[3],"answer":"Masz siedem dni."}'

    monkeypatch.setattr(comparison, "reply_pieces", reply)
    monkeypatch.setattr(comparison, "RECORDS", tmp_path)
    mark = Disputed(pages=(3,), words=("Masz siedem dni",))
    source = STATUTE.model_copy(update={"disputed": (mark,)})
    model = AnswerModel("local/model", 5, api_base="http://127.0.0.1:1")
    [given] = await run_model(model, [FOUND], [source])
    assert (given.outcome, given.answer, given.citations) == ("disputed", "", [])


async def test_a_kept_answer_is_not_paid_again_and_its_quote_is_read_by_the_code_of_today(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    async def reply(
        model: AnswerModel, messages: list[Message], key: object, call: Call, shape: object
    ) -> AsyncGenerator[str]:
        assert (model.name, key, shape) == ("local/model", None, Reply)
        asked.append(messages[-1]["content"])
        yield '{"sentences":[3],'
        await asyncio.sleep(0.02)
        yield '"answer":"Masz siedem dni."}'
        call.usd = 0.5

    monkeypatch.setattr(comparison, "reply_pieces", reply)
    monkeypatch.setattr(comparison, "RECORDS", tmp_path)
    model = AnswerModel("local/model", 5, api_base="http://127.0.0.1:1")
    [first] = await run_model(model, [FOUND], [STATUTE])
    assert (first.outcome, first.answer, first.usd) == ("answered", "Masz siedem dni.", 0.5)
    assert [citation.text for citation in first.citations] == [QUOTE]
    assert first.checked_s is not None
    assert first.checked_s >= 0.02  # the first words, not the numbers of the sentences

    file = records_file(model, "service")
    _ = file.write_text(file.read_text().replace(QUOTE, "an older cut"))
    assert await run_model(model, [FOUND], [STATUTE]) == [first]
    assert len(asked) == 1


async def test_a_reply_that_broke_off_after_its_first_words_is_counted_so_the_second_time_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def reply(*_: object) -> AsyncGenerator[str]:
        for letter in '{"sentences":[3],"answer":"Masz 7 dni.\tZgłoś"}':  # a raw tab is not JSON
            yield letter

    monkeypatch.setattr(comparison, "reply_pieces", reply)
    monkeypatch.setattr(comparison, "RECORDS", tmp_path)
    model = AnswerModel("local/model", 5, api_base="http://127.0.0.1:1")
    [given] = await run_model(model, [FOUND], [STATUTE])
    assert (given.outcome, given.answer) == ("broken", "Masz 7 dni.")


async def test_the_table_gives_each_model_its_own_answers_and_the_local_one_every_fifth(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked = [Question(ANSWERABLE.model_copy(update={"id": f"q{n}"}), [TERMS]) for n in range(10)]
    right = {HAIKU.name: 4, SONNET.name: 9, BIELIK.name: 1}

    async def load(first: int | None) -> tuple[list[Question], list[Source]]:
        return asked[:first], [STATUTE]

    async def run(
        model: AnswerModel, questions: list[Question], _sources: object, _at_once: int = 1
    ) -> list[Record]:
        return [record(answer=model.name)] * right[model.name] + [
            record(quote="Składka jest płatna z góry.", answer=f"{model.name} is wrong")
        ] * (len(questions) - right[model.name])

    monkeypatch.setattr(comparison, "load_questions", load)
    monkeypatch.setattr(comparison, "run_model", run)
    table, wrong = await measure(None)
    assert [line.split(" | ")[:2] for line in table.splitlines() if "| Claude" in line] == [
        ["| Claude Haiku 5.5", "4 of 10"],
        ["| Claude Sonnet 5.6", "9 of 10"],
    ]
    assert "| Bielik 7B, on a laptop | 1 of 2 |" in table
    assert ["q9" in line and f"{SONNET.name} is wrong" in line for line in wrong] == [True]


async def test_the_passages_are_found_again_for_another_index_and_after_a_change_of_the_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index, asked = "terms-1", list[str]()

    class Client:
        async def get_aliases(self) -> SimpleNamespace:
            other = SimpleNamespace(alias_name="other", collection_name="other-1")
            ours = SimpleNamespace(alias_name=INDEX, collection_name=index)
            return SimpleNamespace(aliases=[other, ours])

        async def close(self) -> None: ...

    class Search:
        async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
            assert documents == {"oc"}
            asked.append(question)
            return [TERMS]

        def close(self) -> None: ...

    code = tmp_path / "retrieval"
    code.mkdir()
    file = code / "index.py"
    _ = file.write_text("k = 2")

    def always(value: object) -> Callable[..., object]:
        def give(*_args: object, **_kwargs: object) -> object:
            return value

        return give

    fakes: dict[str, object] = {
        "AsyncQdrantClient": always(Client()),
        "TermsSearch": always(Search()),
        "search_scope": always({"oc"}),
        "PASSAGES": tmp_path / "passages.json",
        "SEARCH_CODE": code,
        **{name: always(None) for name in ("encoder", "lemmatizer", "reranker")},
    }
    for name, fake in fakes.items():
        monkeypatch.setattr(comparison, name, fake)

    async def times() -> int:
        assert await find_passages([ANSWERABLE], []) == [Question(ANSWERABLE, [TERMS])]
        return len(asked)

    assert [await times(), await times()] == [1, 1]
    index = "terms-2"
    assert [await times(), await times()] == [2, 2]
    _ = file.write_text("k = 60")
    assert [await times(), await times()] == [3, 3]


type Batches = list[list[str]]


@pytest.fixture
def batches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Batches:
    """The questions of each batch. The first has no reply to q2; q1 gets the wrong sentence."""
    sent_to: Batches = []

    async def finished(
        _model: object, sent: Mapping[str, list[Message]], *_: object
    ) -> dict[str, Finished]:
        assert all(f"Pytanie {name}?" in one[-1]["content"] for name, one in sent.items())
        sent_to.append(list(sent))
        came = [name for name in sent if name != "q2" or len(sent_to) > 1]
        sentence = {name: 2 if name == "q1" else 3 for name in came}
        return {
            name: Finished(f'{{"sentences":[{sentence[name]}],"answer":"{name}"}}', 0.5)
            for name in came
        }

    async def load(first: int | None) -> tuple[list[Question], list[Source]]:
        return ASKED[:first], [STATUTE]

    monkeypatch.setattr(comparison, "finished", finished)
    monkeypatch.setattr(comparison, "load_questions", load)
    monkeypatch.setattr(comparison, "RECORDS", tmp_path)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key")
    return sent_to


ASKED = [
    Question(
        ANSWERABLE.model_copy(update={"id": f"q{n}", "question": f"Pytanie q{n}?"}), [OTHER, TERMS]
    )
    for n in range(3)
]


async def test_a_batch_with_a_missing_reply_fails_and_the_paid_ones_are_kept(
    batches: Batches,
) -> None:
    with pytest.raises(BatchError, match="q2"):
        await run_batch(SONNET, ASKED, [STATUTE])
    given = await run_batch(SONNET, ASKED, [STATUTE])
    assert batches == [["q0", "q1", "q2"], ["q2"]]
    assert [(one.id, one.answer, one.usd) for one in given] == [
        (name, name, 0.5) for name in ("q0", "q1", "q2")
    ]
    assert not records_file(SONNET, "service").exists()  # its table needs the seconds


async def test_a_batch_is_marked_like_the_live_answers(batches: Batches) -> None:
    with pytest.raises(BatchError):
        await measure_batch(None)
    first, *_, wrong = await measure_batch(None)
    assert first == "Claude Sonnet 5.6 in a batch: good 2 of 3, 1.50 USD"
    assert "q1" in wrong
    assert len(batches) == 2


async def test_a_batch_without_a_key_says_so(
    batches: Batches, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(comparison, "Settings", lambda: SimpleNamespace(anthropic_api_key=None))
    with pytest.raises(BatchError, match="ANTHROPIC_API_KEY"):
        await run_batch(SONNET, ASKED, [STATUTE])
    assert batches == []
