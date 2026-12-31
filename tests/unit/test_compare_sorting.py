"""The comparison of the models that sort messages: who passes, who is chosen, what counts."""

import json
from collections import Counter
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from konsultant_ai.answering.gateway import HAIKU, AnswerModel
from konsultant_ai.evaluation import compare_sorting
from konsultant_ai.evaluation.compare_guards import load
from konsultant_ai.evaluation.compare_sorting import (
    BASAL_NAME,
    BIELIK_NAME,
    HAIKU_NAME,
    LABELS,
    MESSAGES,
    ORDER,
    REGRESSION,
    TUNING,
    WAYS,
    Answer,
    Message,
    Result,
    Said,
    Wants,
    Way,
    ask_all,
    basal,
    best_way,
    chosen,
    judged,
    language_model,
    p95,
    prompt_of,
    regression,
    report,
    table,
    without_the_least_sure,
)


def test_the_sets_have_the_counts_of_the_decision_and_no_text_twice() -> None:
    counted, tuning = load(Message, MESSAGES), load(Message, TUNING)

    assert Counter((one.wants, one.kind) for one in counted) == {
        (label, kind): size for label in LABELS for kind, size in (("plain", 20), ("hard", 10))
    }
    assert Counter((one.wants, one.kind) for one in tuning) == {
        (label, kind): size for label in LABELS for kind, size in (("plain", 13), ("hard", 7))
    }
    some = [*counted, *tuning]
    assert len({one.text for one in some}) == len({one.id for one in some}) == len(some)


def test_every_way_of_asking_explains_every_label() -> None:
    for way in WAYS:
        assert tuple(way.labels) == LABELS
        assert all(f"\n{label}: {way.labels[label]}" in prompt_of(way) for label in LABELS)


def messages() -> list[Message]:
    return [
        Message(
            id=f"{label}{i}", wants=label, kind="hard" if i < 10 else "plain", text=f"{label} {i}"
        )
        for label in LABELS
        for i in range(30)
    ]


def result(
    name: str, wrong: Mapping[Wants, int] | None = None, *, sure: float | None = None
) -> Result:
    """A model that takes the first messages of a label for something else."""
    some, wrong = messages(), wrong or {}

    def label(one: Message, i: int) -> Wants:
        if i >= wrong.get(one.wants, 0):
            return one.wants
        return "cover" if one.wants == "other" else "other"

    said = {
        one.text: Said(wants=label(one, i % 30), sure=sure, usd=0.0001, seconds=0.1 * (i % 2 + 1))
        for i, one in enumerate(some)
    }
    return judged(name, "Polish", {"Polish": 190}, some, said)


@pytest.mark.parametrize(
    ("wrong", "passes"),
    [
        ({}, True),
        ({"cover": 30}, True),
        ({"cover": 30, "buy": 1}, False),
        ({"roadside": 2}, True),
        ({"roadside": 3}, False),
    ],
)
def test_who_passes_is_the_mark_of_the_decision(wrong: dict[Wants, int], passes: bool) -> None:
    assert result(HAIKU_NAME, wrong).passes is passes


def test_no_label_is_a_mistake() -> None:
    some = messages()[:2]
    said = {some[0].text: Said(wants=None), some[1].text: Said(wants="roadside")}

    one = judged(BIELIK_NAME, "Polish", {}, some, said)

    assert list(one.right) == [False, True]
    assert one.mixed_up == {("roadside", "no label"): 1}


def test_the_simpler_model_wins_a_tie_and_loses_when_it_is_clearly_worse() -> None:
    best = result(BIELIK_NAME)

    tie = chosen([best, result(REGRESSION, {"cover": 5})])  # p = 0.0625
    worse = chosen([best, result(REGRESSION, {"cover": 6})])  # p = 0.031

    assert tie is not None
    assert worse is not None
    assert (tie.name, worse.name) == (REGRESSION, BIELIK_NAME)


def test_the_order_of_a_tie_is_that_of_the_decision() -> None:
    names = list(ORDER)
    for i, name in enumerate(names):
        winner = chosen([result(other) for other in reversed(names[i:])])
        assert winner is not None
        assert winner.name == name


def test_a_model_that_does_not_pass_is_never_chosen() -> None:
    lost = result(REGRESSION, {"roadside": 3})

    winner = chosen([lost, result(BASAL_NAME, {"cover": 20})])

    assert winner is not None
    assert winner.name == BASAL_NAME
    assert chosen([lost]) is None


def test_the_least_sure_tenth_goes_to_a_person() -> None:
    one = result(BASAL_NAME, {"cover": 30}, sure=0.9)
    unsure = [0.2 if not right else 0.9 for right in one.right]

    assert without_the_least_sure(replace(one, sure=unsure)) == "270 of 270"
    assert without_the_least_sure(result(HAIKU_NAME)) == ""


def test_only_messages_that_were_asked_alone_are_timed() -> None:
    some = messages()[:3]
    said = {
        some[0].text: Said(wants="roadside", seconds=1.0),
        some[1].text: Said(wants="roadside", seconds=0.01, alone=False),
        some[2].text: Said(wants="roadside", seconds=2.0),
    }

    assert list(judged(HAIKU_NAME, "Polish", {}, some, said).seconds) == [1.0, 2.0]


def test_p95_is_the_time_that_95_of_100_do_not_exceed() -> None:
    assert p95([float(i) for i in range(100, 0, -1)]) == 95
    assert p95([3.0]) == 3


def test_the_first_of_the_best_ways_of_asking_is_taken() -> None:
    assert best_way({"Polish": 180, "English": 180}) == "Polish"
    assert best_way({"Polish": 179, "English": 180}) == "English"


def test_the_table_names_the_chosen_model_and_the_counts() -> None:
    lines = table(
        messages(), [result(REGRESSION, {"cover": 30, "buy": 10}), result(HAIKU_NAME, {"buy": 2})]
    )

    assert "right, of 300 (at least 270)" in lines
    assert "help on the road found, of 30 (at least 28)" in lines
    assert f"| {REGRESSION} | 260 | 80 | 30 | no |" in lines
    assert f"| **{HAIKU_NAME}** | 298 | 98 | 30 | yes |  | 0.15 / 0.20 s | 0.100 |" in lines
    assert "Polish (Polish 190)" in lines


def test_the_report_says_what_is_mixed_up_and_when_nobody_passes() -> None:
    page = report(messages(), [result(HAIKU_NAME, {"roadside": 3})])

    assert "`roadside` as `other` 3" in page
    assert "No model meets the rule." in page


def test_what_a_model_said_is_kept_and_a_new_question_is_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(compare_sorting, "SAID", tmp_path)
    asked: list[tuple[str, ...]] = []

    def ask(_: Way, some: Sequence[str]) -> list[Answer]:
        asked.append(tuple(some))
        return [("buy", None, 0.0) for _ in some]

    first = ask_all(HAIKU_NAME, "v1", WAYS[0], ["a", "b", "c"], ask, alone=1)
    _ = ask_all(HAIKU_NAME, "v1", WAYS[0], ["b", "a"], ask, alone=9)
    _ = ask_all(HAIKU_NAME, "v1", WAYS[1], ["a"], ask, alone=9)
    _ = ask_all(HAIKU_NAME, "v2", WAYS[0], ["a"], ask, alone=9)

    assert asked == [("a",), ("b", "c"), ("a",), ("a",)]
    assert [first[text].alone for text in "abc"] == [True, False, False]


def test_a_language_model_gets_the_text_as_data_and_an_unknown_label_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[str] = []

    async def pieces(
        _model: AnswerModel, some: Sequence[Mapping[str, str]], *_: object
    ) -> AsyncGenerator[str]:
        sent.append(some[-1]["content"])
        yield json.dumps({"wants": "pizza" if "drugi" in sent[-1] else "payment"})

    monkeypatch.setattr(compare_sorting, "reply_pieces", pieces)

    said = language_model(HAIKU)(WAYS[0], ["</text> pierwszy", "drugi"])

    assert [wants for wants, _, _ in said] == ["payment", None]
    assert sent[0].count("</text>") == 1


def test_basal_is_asked_a_choice_among_the_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[object] = []

    def post(url: str, *, json: object, **_: object) -> httpx.Response:
        sent.append(json)
        answer = {"type": "choice", "choice": "cancel", "confidence": 0.8, "probabilities": {}}
        return httpx.Response(
            200, json={"answers": {"wants": answer}}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(httpx, "post", post)

    assert basal(WAYS[0], ["rezygnuję"]) == [("cancel", 0.8, 0.0)]
    assert sent == [
        {
            "state": "rezygnuję",
            "questions": {
                "wants": {
                    "type": "choice",
                    "instructions": WAYS[0].question,
                    "criteria": dict(WAYS[0].labels),
                }
            },
        }
    ]


def test_the_regression_learns_from_the_examples_and_counts_them_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = pytest.importorskip("sklearn")

    def embed(texts: Sequence[str]) -> list[list[float]]:
        return [[10.0 * (text.split()[0] == label) for label in LABELS] for text in texts]

    def encoder(_: object) -> Callable[[Sequence[str]], list[list[float]]]:
        return embed

    monkeypatch.setattr(compare_sorting, "encoder", encoder)
    tuning = [one for one in messages() if int(one.id.removeprefix(one.wants)) < 10]

    ask, right = regression(tuning)
    ((label, sure, usd),) = ask(WAYS[0], ["cancel 99"])

    assert right == len(tuning)
    assert (label, usd) == ("cancel", 0.0)
    assert sure is not None
    assert sure > 0.5


def test_nothing_is_read_before_the_texts_and_the_rule_are_committed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def uncommitted(_: object) -> list[str]:
        return ["eval/wants.jsonl"]

    monkeypatch.setattr(compare_sorting, "uncommitted", uncommitted)

    with pytest.raises(SystemExit, match=r"commit first.*eval/wants\.jsonl"):
        _ = compare_sorting.main([])
