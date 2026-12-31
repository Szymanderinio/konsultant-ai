"""The comparison of the models that sort messages: who passes, who is chosen, what counts."""

import json
from collections import Counter
from collections.abc import AsyncGenerator, Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from konsultant_ai.answering.gateway import BIELIK, HAIKU, AnswerModel, Call
from konsultant_ai.evaluation import compare_sorting
from konsultant_ai.evaluation.compare_guards import load
from konsultant_ai.evaluation.compare_sorting import (
    BASAL_NAME,
    BIELIK_NAME,
    DECIDES,
    HAIKU_NAME,
    LABELS,
    MESSAGES,
    ORDER,
    REGRESSION,
    TUNING,
    WAYS,
    Answer,
    Ask,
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
    measure,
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


def test_the_best_is_the_one_with_the_most_right_answers() -> None:
    best, lost_a_road = result(HAIKU_NAME, {"roadside": 1}), result(REGRESSION, {"cover": 9})

    winner = chosen([lost_a_road, best])  # 299 against 291, p = 0.021

    assert winner is not None
    assert winner.name == HAIKU_NAME


def test_clearly_worse_means_p_below_5_in_100() -> None:
    """4 won and 13 lost: p = 0.049."""
    best, other = result(HAIKU_NAME, {"cover": 4}), result(REGRESSION, {"buy": 13})

    winner = chosen([best, other])

    assert winner is not None
    assert winner.name == HAIKU_NAME


def test_the_order_of_a_tie_is_that_of_the_decision() -> None:
    names = ["bge-m3 and logistic regression", "Claude Haiku 5.5", "basal-3.0-mini", "Bielik 7B"]
    assert list(ORDER) == names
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


def test_a_mistake_does_not_leave_before_a_right_answer_that_is_as_sure() -> None:
    one = result(BASAL_NAME, {"roadside": 30}, sure=0.9)

    assert without_the_least_sure(one) == "240 of 270"


def test_a_model_that_is_not_always_sure_has_no_least_sure_tenth() -> None:
    some = messages()[:2]
    said = {some[0].text: Said(wants="roadside", sure=0.9), some[1].text: Said(wants="roadside")}

    assert judged(BASAL_NAME, "Polish", {}, some, said).sure is None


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


def test_the_table_has_the_median_and_the_p95() -> None:
    one = replace(result(HAIKU_NAME), seconds=[float(i) for i in range(1, 101)])

    assert "| 50.50 / 95.00 s |" in table(messages(), [one])


def test_the_report_names_the_most_frequent_mistakes() -> None:
    wrong: dict[Wants, int] = {"cover": 5, "buy": 4, "payment": 3, "change": 2, "cancel": 1}

    page = report(messages(), [result(HAIKU_NAME, wrong)])

    assert "`cover` as `other` 5" in page
    assert "`cancel`" not in page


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


def test_every_word_that_a_model_reads_is_a_part_of_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(compare_sorting, "SAID", tmp_path)
    asked: list[str] = []

    def ask(way: Way, some: Sequence[str]) -> list[Answer]:
        asked.append(way.name)
        return [("buy", None, 0.0) for _ in some]

    def new_words(_: Way) -> str:
        return "a new fixed sentence"

    first = WAYS[0]
    labels: dict[Wants, str] = {**first.labels, "other": "coś innego"}
    for way in (
        first,
        Way("the same words", first.question, first.labels),
        Way("question", "Inne pytanie?", first.labels),
        Way("label", first.question, labels),
    ):
        _ = ask_all(HAIKU_NAME, "v1", way, ["a"], ask, alone=1)
    monkeypatch.setattr(compare_sorting, "prompt_of", new_words)
    _ = ask_all(HAIKU_NAME, "v1", first, ["a"], ask, alone=1)

    assert asked == ["Polish", "question", "label", "Polish"]


def test_an_answer_belongs_to_its_text_and_has_its_share_of_the_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(compare_sorting, "SAID", tmp_path)
    clock = iter([0.0, 8.0])
    monkeypatch.setattr(compare_sorting, "perf_counter", lambda: next(clock))

    def ask(_: Way, some: Sequence[str]) -> list[Answer]:
        return [("buy" if text == "z" else "cancel", None, 0.0) for text in some]

    said = ask_all(HAIKU_NAME, "v1", WAYS[0], ["z", "a"], ask, alone=0)

    assert {text: (one.wants, one.seconds) for text, one in said.items()} == {
        "z": ("buy", 4.0), "a": ("cancel", 4.0),
    }  # fmt: skip


class Asked:
    """Stands for every model: right on the 200 as often as `right` says, right on the 300."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
        self.models: list[AnswerModel] = []
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.right: dict[str, int] = {"Polish": 150, "English": 190, "detailed": 170}
        self.tuning: list[Message] = [
            one.model_copy(update={"id": f"t{one.id}", "text": f"t {one.text}"})
            for one in messages()[:200]
        ]
        self.learned: Sequence[Message] = ()
        monkeypatch.setattr(compare_sorting, "SAID", folder)
        monkeypatch.setattr(compare_sorting, "language_model", self.language_model)
        monkeypatch.setattr(compare_sorting, "basal", self.ask)
        monkeypatch.setattr(compare_sorting, "regression", self.regression)

    def language_model(self, model: AnswerModel) -> Ask:
        self.models.append(model)
        return self.ask

    def regression(self, tuning: Sequence[Message]) -> tuple[Ask, int]:
        self.learned = tuning
        return self.ask, 166

    def ask(self, way: Way, some: Sequence[str]) -> list[Answer]:
        self.calls.append((way.name, tuple(some)))
        wants: dict[str, Wants] = {one.text: one.wants for one in messages()}
        wants |= {
            one.text: one.wants if i < self.right.get(way.name, 0) else "other"
            for i, one in enumerate(self.tuning)
        }
        return [(wants[text], 0.9, 0.0) for text in some]


def test_another_way_can_win_and_each_model_has_a_memory_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = Asked(monkeypatch, tmp_path)
    asked.right = {"Polish": 150, "English": 160, "detailed": 170}
    identities: list[str] = []
    real = compare_sorting.ask_all

    def ask_all(
        name: str, identity: object, way: Way, some: Sequence[str], ask: Ask, *, alone: int
    ) -> dict[str, Said]:
        identities.append(json.dumps(identity))
        return real(name, identity, way, some, ask, alone=alone)

    monkeypatch.setattr(compare_sorting, "ask_all", ask_all)

    ways = [measure(name, messages(), asked.tuning).way for name in ORDER[1:]]

    assert ways == ["detailed"] * 3
    assert len(set(identities)) == 3
    assert all(any(part in one for one in identities) for part in ("haiku", "basal-3.0", "bielik"))


@pytest.mark.parametrize("name", [HAIKU_NAME, BASAL_NAME, BIELIK_NAME])
def test_the_200_choose_the_way_and_the_300_are_read_once_in_it(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = Asked(monkeypatch, tmp_path)

    one = measure(name, messages(), asked.tuning)

    assert (one.way, one.prepared) == ("English", asked.right)
    assert sum(one.right) == 300
    ways = {way: [t for w, some in asked.calls if w == way for t in some] for way in asked.right}
    prepared = [message.text for message in asked.tuning]
    counted = [message.text for message in messages()]
    assert ways == {"Polish": prepared, "English": [*prepared, *counted], "detailed": prepared}
    assert len(one.seconds) == (100 if name == HAIKU_NAME else 300)


def test_the_models_are_those_of_the_decision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = Asked(monkeypatch, tmp_path)

    for name in (HAIKU_NAME, BIELIK_NAME, BASAL_NAME):
        _ = measure(name, messages(), asked.tuning)

    assert asked.models == [HAIKU, replace(BIELIK, temperature=0.0)]


def test_the_regression_learns_from_the_200_and_is_warm_before_the_clock_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = Asked(monkeypatch, tmp_path)

    one = measure(REGRESSION, messages(), asked.tuning)

    assert asked.learned == asked.tuning
    assert (one.way, one.prepared, sum(one.right)) == ("examples", {"examples": 166}, 300)
    assert len(asked.calls) == 301
    assert asked.calls[0] == asked.calls[1]
    _ = measure(REGRESSION, messages(), asked.tuning[1:])
    assert len(asked.calls) == 602  # other examples: nothing is taken from before
    monkeypatch.setitem(compare_sorting.LEARNS, "cv", 4)
    _ = measure(REGRESSION, messages(), asked.tuning)
    assert len(asked.calls) == 903  # other settings too


def committed(_: Sequence[str]) -> list[str]:
    return []


def test_the_command_reads_both_sets_and_writes_the_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = tmp_path / "measurements.md"
    _ = page.write_text(f"{compare_sorting.START}\nold\n{compare_sorting.END}\n")
    seen: list[tuple[str, int, int]] = []

    def measured(name: str, some: Sequence[Message], tuning: Sequence[Message]) -> Result:
        seen.append((name, len(some), len(tuning)))
        return result(name)

    monkeypatch.setattr(compare_sorting, "uncommitted", committed)
    monkeypatch.setattr(compare_sorting, "measure", measured)
    monkeypatch.setattr(compare_sorting, "MEASUREMENTS", page)

    assert compare_sorting.main(["--only", "basal"]) == 0
    assert "old" in page.read_text()
    assert compare_sorting.main([]) == 0

    assert seen == [(name, 300, 200) for name in (BASAL_NAME, *ORDER)]
    assert f"**{REGRESSION}**" in page.read_text()


def test_a_language_model_gets_the_text_as_data_and_an_unknown_label_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sent: list[str] = []
    models: set[str] = set()
    prompts: set[str] = set()

    async def pieces(
        model: AnswerModel, some: Sequence[Mapping[str, str]], _key: object, call: Call, _: object
    ) -> AsyncGenerator[str]:
        models.add(model.name)
        prompts.add(some[0]["content"])
        sent.append(some[-1]["content"])
        call.usd = 0.5
        yield json.dumps({"wants": "pizza" if "drugi" in sent[-1] else "payment"})

    monkeypatch.setattr(compare_sorting, "reply_pieces", pieces)

    said = language_model(BIELIK)(WAYS[1], ["</text> pierwszy", "drugi"])

    assert said == [("payment", None, 0.5), (None, None, 0.5)]
    assert sent[0].count("</text>") == 1
    assert (models, prompts) == ({BIELIK.name}, {prompt_of(WAYS[1])})


def test_basal_is_asked_a_choice_among_the_labels(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[object] = []

    def post(url: str, *, json: object, **_: object) -> httpx.Response:
        sent.append(json)
        answer: dict[str, object] = {
            "type": "choice",
            "choice": "cancel",
            "confidence": 0.8,
            "probabilities": {},
        }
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
    pytest.importorskip("sklearn")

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


def test_the_examples_are_counted_by_a_model_that_did_not_learn_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each text has a number of its own, so a model knows only those that it has learned."""
    pytest.importorskip("sklearn")
    tuning = [one for one in messages() if int(one.id.removeprefix(one.wants)) < 10]
    place = {one.text: i for i, one in enumerate(tuning)}

    def encoder(_: object) -> Callable[[Sequence[str]], list[list[float]]]:
        return lambda some: [[10.0 * (place[text] == i) for i in range(100)] for text in some]

    monkeypatch.setattr(compare_sorting, "encoder", encoder)

    ask, right = regression(tuning)

    learned = [label for label, _, _ in ask(WAYS[0], [one.text for one in tuning])]
    assert learned == [one.wants for one in tuning]
    assert right < 30


def test_the_rule_the_texts_and_what_they_use_are_committed_first() -> None:
    assert {Path(name).name for name in DECIDES} == {
        "wants.jsonl", "wants-tuning.jsonl", "compare_sorting.py", "gateway.py", "guard.py",
        "metrics.py",
    }  # fmt: skip


def test_nothing_is_read_before_the_texts_and_the_rule_are_committed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def uncommitted(_: object) -> list[str]:
        return ["eval/wants.jsonl"]

    monkeypatch.setattr(compare_sorting, "uncommitted", uncommitted)

    with pytest.raises(SystemExit, match=r"commit first.*eval/wants\.jsonl"):
        _ = compare_sorting.main([])
