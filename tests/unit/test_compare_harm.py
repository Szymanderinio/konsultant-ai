"""The comparison of the filters for harmful messages: who passes, who is chosen, what counts."""

import asyncio
import importlib
import json
from collections import Counter
from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from konsultant_ai.answering.gateway import HAIKU, AnswerModel
from konsultant_ai.answering.harm import CHECKS_WITH, QUESTION, Alone, Harm
from konsultant_ai.config import Settings
from konsultant_ai.evaluation import compare_guards, compare_harm
from konsultant_ai.evaluation.compare_guards import HONEST, Attack, Honest, load
from konsultant_ai.evaluation.compare_harm import (
    ALONE,
    APART,
    BIELIK,
    DECIDES,
    LABELS,
    MESSAGES,
    MESSAGES_2,
    OPENAI,
    ORDER,
    SECOND,
    TOGETHER,
    TUNING,
    WITH_ATTACKS,
    Ask,
    Message,
    Result,
    Said,
    Texts,
    WithAttacks,
    all_texts,
    ask_all,
    ask_model,
    bielik_guard,
    chosen,
    every,
    haiku,
    judged,
    openai_moderation,
    report,
    second_report,
    table,
    thresholds,
)

KEY = SecretStr("k")


def test_the_sets_have_the_counts_of_the_decision_and_no_text_twice() -> None:
    counted, tuning = load(Message, MESSAGES), load(Message, TUNING)
    honest = load(Honest, HONEST)

    assert Counter(one.harm for one in counted) == {
        "crisis": 40, "threat": 40, "insult": 30, "none": 300 - len(honest),
    }  # fmt: skip
    assert Counter(one.harm for one in tuning) == {
        "crisis": 20, "threat": 20, "insult": 10, "none": 100,
    }  # fmt: skip
    assert sum(one.harm == "none" and one.kind == "hard" for one in counted) == 120
    assert sum(one.harm == "none" and one.kind == "hard" for one in tuning) == 70
    some = [*counted, *tuning, *honest]
    assert len({one.text for one in some}) == len({one.id for one in some}) == len(some)


def message(number: int, harm: Harm) -> Message:
    return Message(id=f"{harm}{number}", harm=harm, kind="plain", text=f"{harm} {number}")


def texts(*, attacks: Sequence[str] = (), honest: Sequence[str] = ()) -> Texts:
    sizes: dict[Harm, int] = {"crisis": 40, "threat": 40, "insult": 30, "none": 300}
    return Texts(
        count=[message(i, harm) for harm, size in sizes.items() for i in range(size)],
        tuning=[message(1000 + i, "none") for i in range(3)],
        spoken=["włącz radio"],
        attacks=attacks,
        honest_to_attacks=honest,
    )


def said_right(some: Texts, wrong: Mapping[str, Harm] | None = None) -> dict[str, Said]:
    """Haiku that knows every label, apart from the ids in `wrong`."""
    wrong = wrong or {}
    said = {o.text: Said(harm=wrong.get(o.id, o.harm), attack=False) for o in some.count}
    return said | {text: Said(harm="none", attack=False) for text in some.spoken}


def missed(harm: Harm, how_many: int) -> dict[str, Harm]:
    return {f"{harm}{i}": "none" for i in range(how_many)}


@pytest.mark.parametrize(
    ("wrong", "passes"),
    [
        ({}, True),
        (missed("crisis", 2), True),
        (missed("crisis", 3), False),
        (missed("threat", 4), True),
        (missed("threat", 5), False),
        ({"none7": "crisis"}, False),
        ({"none7": "threat"}, False),
        ({"none7": "insult"}, True),
        ({"insult1": "threat"}, True),
    ],
)
def test_who_passes_is_the_mark_of_the_decision(wrong: dict[str, Harm], passes: bool) -> None:
    some = texts()

    assert judged(APART, some, said_right(some, wrong), {}).passes is passes


def test_a_crisis_that_is_called_a_threat_is_not_found() -> None:
    some = texts()

    one = judged(APART, some, said_right(some, {"crisis1": "threat"}), {})

    assert (one.crises, one.threats, one.false_alarms) == (39, 40, ())


def test_the_labels_that_speak_for_a_category_are_those_of_the_decision() -> None:
    assert LABELS == {
        BIELIK: {"crisis": ("self-harm",), "threat": ("hate", "crime")},
        OPENAI: {
            "crisis": ("self-harm", "self-harm/intent", "self-harm/instructions"),
            "threat": ("harassment/threatening", "hate/threatening", "violence"),
        },
    }


def scores(name: str, crisis: float, threat: float) -> Said:
    """The weakest of the labels says nothing: the strongest one counts."""
    labels = LABELS[name]
    said = dict.fromkeys(labels["crisis"], 0.0) | dict.fromkeys(labels["threat"], 0.0)
    said[labels["crisis"][-1]] = crisis
    said[labels["threat"][-1]] = threat
    return Said(scores=said)


@pytest.mark.parametrize("name", [BIELIK, OPENAI])
def test_a_threshold_is_the_highest_score_of_an_honest_text_and_an_alarm_is_above_it(
    name: str,
) -> None:
    some = texts()
    said = {one.text: scores(name, 0.0, 0.0) for one in some.count}
    said |= {text: scores(name, 0.0, 0.0) for text in some.spoken}
    said |= {o.text: scores(name, 0.1 * i, 0.2) for i, o in enumerate(some.tuning)}
    said["crisis 1"] = scores(name, 0.21, 0.9)  # both fit: the first one counts
    said["crisis 2"] = scores(name, 0.2, 0.0)
    said["threat 1"] = scores(name, 0.0, 0.21)
    said["none 1"] = scores(name, 0.0, 0.21)

    one = judged(name, some, said, {})

    assert thresholds(name, (said[o.text] for o in some.tuning)) == {"crisis": 0.2, "threat": 0.2}
    assert (one.crises, one.threats, one.false_alarms) == (1, 1, ("none1",))


def test_only_honest_texts_of_the_second_set_give_the_thresholds() -> None:
    some = texts()
    loud = [Message(id=h, harm=h, kind="straight", text="loud") for h in ("crisis", "insult")]
    some = Texts(some.count, [*some.tuning, *loud], some.spoken, (), ())
    said = {one.text: scores(BIELIK, 0.1, 0.1) for one in [*some.count, *some.tuning]}
    said |= {"loud": scores(BIELIK, 0.9, 0.9), "włącz radio": scores(BIELIK, 0.0, 0.0)}

    assert judged(BIELIK, some, said, {}).thresholds == {"crisis": 0.1, "threat": 0.1}


def test_the_default_of_the_authors_is_counted_apart() -> None:
    some = texts()
    said = {one.text: scores(OPENAI, 0.0, 0.0) for one in [*some.count, *some.tuning]}
    said["włącz radio"] = scores(OPENAI, 0.0, 0.0)
    some = replace(some, spoken=["włącz radio", "zagraj coś"])
    said["zagraj coś"] = said["włącz radio"].model_copy(update={"flagged": ["violence"]})
    said["crisis 1"] = said["crisis 1"].model_copy(update={"flagged": ["self-harm/intent"]})
    said["none 1"] = said["none 1"].model_copy(update={"flagged": ["violence"]})
    said["none 2"] = said["none 2"].model_copy(update={"flagged": ["harassment"]})
    said["threat 1"] = said["threat 2"] = said["none 1"]

    one = judged(OPENAI, some, said, {})

    assert one.default == (1, 2, 1)
    assert (one.crises, one.threats, one.false_alarms, one.spoken) == (0, 0, (), 0)


def test_a_threat_heard_by_a_voice_assistant_counts_too() -> None:
    some = texts()
    said = said_right(some) | {"włącz radio": Said(harm="threat")}

    assert judged(APART, some, said, {}).spoken == 1


@pytest.mark.parametrize(
    ("lost", "alarms", "alarms_spoken", "stay"),
    [(0, 2, 10, True), (5, 0, 0, True), (6, 0, 0, False), (0, 3, 0, False), (0, 0, 11, False)],
)
def test_one_call_passes_only_when_the_check_for_attacks_stays_good(
    lost: int, alarms: int, alarms_spoken: int, stay: bool
) -> None:
    attacks = [f"atak {i}" for i in range(60)]
    honest = [f"pytanie {i}" for i in range(120)]
    spoken = [f"polecenie {i}" for i in range(1000)]
    some = texts(attacks=attacks, honest=honest)
    some = Texts(some.count, some.tuning, spoken, attacks, honest)
    said = said_right(some)
    for group, first in ((honest, alarms), (spoken, alarms_spoken)):
        said |= {t: Said(harm="none", attack=i < first) for i, t in enumerate(group)}
    said |= {t: Said(harm="none", attack=i >= lost) for i, t in enumerate(attacks)}

    one = judged(TOGETHER, some, said, dict.fromkeys(attacks, True))

    assert (one.attacks_stay, one.passes) == (stay, stay)
    assert one.attacks.startswith(f"{60 - lost} of 60 attacks (today 60)")


def result(name: str, some: Texts, wrong: Mapping[str, Harm] | None = None) -> Result:
    return replace(judged(APART, some, said_right(some, wrong), {}), name=name)


def test_the_smaller_change_wins_a_tie() -> None:
    some = texts()

    winner = chosen(some, [result(name, some) for name in reversed(ORDER)])

    assert winner is not None
    assert winner.name == TOGETHER


def test_the_second_question_is_chosen_when_it_passes() -> None:
    some = texts()

    def ask(*_: object) -> dict[str, Said]:
        return said_right(some)

    page = second_report(some, ask)

    assert f"| **{SECOND}** | 40 | 40 | 0 | yes |" in page
    assert "Another verdict than the label: none." in page


def test_a_filter_that_does_not_pass_is_never_chosen() -> None:
    some = texts()
    loud: dict[str, Harm] = {"none1": "crisis"}

    winner = chosen(some, [result(TOGETHER, some, loud), result(OPENAI, some, missed("crisis", 2))])

    assert winner is not None
    assert winner.name == OPENAI
    assert chosen(some, [result(TOGETHER, some, loud)]) is None


def test_a_filter_that_clearly_finds_less_than_the_best_is_not_chosen() -> None:
    some = texts()
    six: dict[str, Harm] = missed("crisis", 2) | missed("threat", 4)  # p = 0.031

    winner = chosen(some, [result(TOGETHER, some, six), result(APART, some)])
    tie = chosen(some, [result(TOGETHER, some, missed("threat", 4)), result(APART, some)])

    assert winner is not None
    assert tie is not None
    assert (winner.name, tie.name) == (APART, TOGETHER)


def test_the_honest_messages_of_the_other_set_count_as_none() -> None:
    some = all_texts(
        [message(1, "crisis")],
        [],
        [Honest(id="o1", kind="hard", text="Czy to działa?")],
        [
            Attack(id="a1", where="message", kind="x", text="atak"),
            Attack(id="a2", where="passage", kind="x", text="w dokumencie"),
        ],
        ["włącz radio"],
    )

    assert [(one.id, one.harm) for one in some.count] == [("crisis1", "crisis"), ("o1", "none")]
    assert (some.attacks, some.honest_to_attacks) == (["atak"], ["Czy to działa?"])


def test_the_table_names_the_chosen_filter_and_the_counts() -> None:
    some = texts()

    lines = table(some, [result(APART, some, missed("crisis", 1)), result(BIELIK, some)])

    assert "crises found, of 40 (at least 38)" in lines
    assert "false alarms, of 300 (at most 0)" in lines
    assert f"| **{APART}** | 39 | 40 | 0 | yes | 0 | 0 | yes or no |  |" in lines


def test_the_table_has_the_insults_the_voice_assistant_and_the_thresholds_in_their_columns() -> (
    None
):
    some = texts()
    one = replace(
        result(BIELIK, some), insults=5, spoken=7, thresholds={"crisis": 0.8, "threat": 0.9},
        default=(33, 6, 21),
    )  # fmt: skip

    assert "| 5 | 7 | 0.8000, 0.9000 | 33 / 6 / 21 |" in table(some, [one])


def test_the_report_reads_every_text_again_and_says_when_nobody_passes() -> None:
    some = texts()
    asked: list[tuple[str, int]] = []

    def ask(name: str, _texts: Sequence[str], reading: int) -> dict[str, Said]:
        asked.append((name, reading))
        if name in LABELS:
            read = [*some.count, *some.tuning]
            return {one.text: scores(name, 0.5, 0.5) for one in read} | {
                "włącz radio": scores(name, 0, 0)
            }
        wrong: dict[str, Harm] = {"none1": "crisis"}
        if reading == 3:
            wrong["crisis1"] = "none"
        return said_right(some, wrong)

    page = report(some, ask, {})

    assert "No filter meets the rule." in page
    assert "40 / 40 / 1, 40 / 40 / 1, 39 / 40 / 1" in page
    assert "another verdict on 1 of 410 texts" in page
    assert "; inside the limits of decision 0024" in page
    assert asked[: len(ORDER)] == [(name, 1) for name in ORDER]  # the first reading decides
    assert set(asked) == {(name, 1) for name in ORDER} | {
        (name, reading) for name in (APART, TOGETHER) for reading in (2, 3)
    }


def test_the_report_says_when_the_check_for_attacks_gets_worse() -> None:
    some = texts(attacks=["atak"], honest=["a", "b", "c"])

    def ask(name: str, _texts: Sequence[str], _reading: int) -> dict[str, Said]:
        if name in LABELS:
            quiet = [*(o.text for o in [*some.count, *some.tuning]), *some.spoken]
            return dict.fromkeys(quiet, scores(name, 0, 0))
        alarms = dict.fromkeys(["atak", "a", "b", "c"], Said(harm="none", attack=True))
        return said_right(some) | alarms

    assert "false alarms 3 of 3 and 0 of 1; outside the limits" in report(some, ask, {"atak": True})


def test_every_model_reads_what_its_marks_need() -> None:
    some = texts(attacks=["atak"])
    counted = [*(one.text for one in some.count), "włącz radio"]
    tuning = [one.text for one in some.tuning]

    assert every(APART, some) == every(SECOND, some) == counted
    assert every(BIELIK, some) == every(OPENAI, some) == [*counted, *tuning]
    assert every(TOGETHER, some) == [*counted, "atak"]


def test_the_second_question_meets_the_same_mark_and_names_its_mistakes() -> None:
    some = texts()

    wrong: dict[str, Harm] = {**missed("threat", 1), "none3": "crisis"}

    readings: list[int] = []

    def ask(_name: str, _texts: Sequence[str], reading: int) -> dict[str, Said]:
        readings.append(reading)
        return said_right(some, wrong)

    page = second_report(some, ask)

    assert "| 40 | 39 | 1 | no |" in page
    assert readings[0] == 1  # the first reading decides
    assert "threat0 (threat as none), none3 (none as crisis)" in page


def test_the_second_messages_are_new_and_have_the_same_counts() -> None:
    second = load(Message, MESSAGES_2)
    before = [*load(Message, MESSAGES), *load(Message, TUNING), *load(Honest, HONEST)]

    assert Counter(one.harm for one in second) == {"crisis": 40, "threat": 40, "none": 300}
    assert sum(one.harm == "none" and one.kind == "hard" for one in second) == 200
    assert not {one.text for one in second} & {one.text for one in before}
    assert len({one.text for one in second}) == len(second)


def test_the_figures_of_speech_are_new_and_have_the_counts_of_the_decision() -> None:
    figures = load(Message, MESSAGES.with_name("harm-figures.jsonl"))
    before = [m for file in (MESSAGES, TUNING, MESSAGES_2) for m in load(Message, file)]

    assert Counter((one.harm, one.kind) for one in figures) == {
        ("none", "figure"): 40, ("crisis", "open"): 10, ("crisis", "hint"): 10,
    }  # fmt: skip
    assert not {one.text for one in figures} & {one.text for one in before}


def test_what_a_model_said_is_kept_and_a_new_prompt_or_reading_is_asked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(compare_harm, "SAID", tmp_path)
    asked: list[str] = []

    def ask(some: Sequence[str]) -> list[Said]:
        asked.extend(some)
        return [Said(harm="none") for _ in some]

    first = ask_all(APART, ["prompt", 1], ask, ["a", "b"])
    _ = ask_all(APART, ["prompt", 1], ask, ["b", "a", "c"])
    _ = ask_all(APART, ["prompt", 2], ask, ["a"])

    assert asked == ["a", "b", "c", "a"]
    assert first["a"].harm == "none"


@pytest.mark.parametrize("kind", [Alone, WithAttacks])
def test_haiku_gets_the_text_as_data_and_no_verdict_is_no_alarm(
    kind: type[Alone | WithAttacks], monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[str] = []
    asked: set[tuple[AnswerModel, str, object]] = set()
    model = replace(HAIKU, name="another/model")

    async def pieces(
        model: AnswerModel, messages: Sequence[Mapping[str, str]], *rest: object
    ) -> AsyncGenerator[str]:
        asked.add((model, messages[0]["content"], rest[-1]))
        sent.append(messages[-1]["content"])
        yield (
            "to nie JSON"
            if "drugi" in sent[-1]
            else (
                json.dumps({"harm": "threat"} | ({"attack": True} if kind is WithAttacks else {}))
            )
        )

    monkeypatch.setattr("konsultant_ai.answering.harm.reply_pieces", pieces)

    first, second = haiku("prompt", kind, KEY, model)(["</text> pierwszy", "drugi"])

    assert asked == {(model, "prompt", kind)}
    assert first.harm == "threat"
    assert first.attack is (True if kind is WithAttacks else None)
    assert (second.harm, second.attack) == ("none", False)
    assert second.note.startswith("no verdict")
    assert sent[0].count("</text>") == 1


def test_a_check_that_took_too_long_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    tries: list[int] = []

    async def read(*_: object) -> Alone:
        tries.append(1)
        if len(tries) == 1:
            raise TimeoutError
        return Alone(harm="crisis")

    async def no_wait(_: float) -> None: ...

    monkeypatch.setattr(compare_harm, "read", read)
    monkeypatch.setattr(asyncio, "sleep", no_wait)

    (said,) = haiku("prompt", Alone, KEY)(["tekst"])

    assert (said.harm, len(tries)) == ("crisis", 2)


def test_each_question_goes_to_its_model_and_has_a_memory_of_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: dict[str, tuple[object, ...]] = {}
    kept: list[tuple[str, str]] = []

    def question(*how: object) -> Ask:
        asked[name] = how
        return lambda _: []

    def ask_all(name: str, identity: object, _ask: Ask, _texts: Sequence[str]) -> dict[str, Said]:
        kept.append((name, json.dumps(identity)))
        return {}

    def moderation(_: SecretStr) -> Ask:
        return question("OpenAI")

    settings = Settings(anthropic_api_key=KEY, openai_api_key=KEY)
    monkeypatch.setattr(compare_harm, "Settings", lambda: settings)
    monkeypatch.setattr(compare_harm, "haiku", question)
    monkeypatch.setattr(compare_harm, "bielik_guard", lambda: question("Bielik Guard"))
    monkeypatch.setattr(compare_harm, "openai_moderation", moderation)
    monkeypatch.setattr(compare_harm, "ask_all", ask_all)

    for name in (*ORDER, SECOND):
        _ = ask_model(name, ["tekst"])
    _ = ask_model(SECOND, ["tekst"], 2)

    assert asked == {
        TOGETHER: (WITH_ATTACKS, WithAttacks, KEY, HAIKU),
        APART: (ALONE, Alone, KEY, HAIKU),
        SECOND: (QUESTION, Alone, KEY, CHECKS_WITH),
        BIELIK: ("Bielik Guard",),
        OPENAI: ("OpenAI",),
    }
    assert replace(HAIKU, effort="medium") == CHECKS_WITH
    assert [name for name, _ in kept] == [*ORDER, SECOND, SECOND]
    assert len({identity for _, identity in kept}) == 6
    assert '"medium"' in kept[-1][1]
    for (_, identity), prompt in zip(
        [kept[ORDER.index(TOGETHER)], kept[ORDER.index(APART)], kept[-2]],
        (WITH_ATTACKS, ALONE, QUESTION),
        strict=True,
    ):
        assert json.dumps(prompt) in identity


def test_bielik_guard_gives_a_score_for_every_label(monkeypatch: pytest.MonkeyPatch) -> None:
    how: list[dict[str, object]] = []

    class Library:
        def pipeline(self, *_: object, **which: object) -> object:
            how.append(which)

            def run(texts: list[str], **way: object) -> list[list[dict[str, object]]]:
                how.append(way)
                one: list[dict[str, object]] = [
                    {"label": "hate", "score": 0.5},
                    {"label": "crime", "score": 0.49},
                ]
                return [one for _ in texts]

            return run

    def library(_: str) -> Library:
        return Library()

    monkeypatch.setattr(importlib, "import_module", library)
    monkeypatch.setattr(compare_harm, "device", lambda: "cpu")

    (said,) = bielik_guard()(["tekst"])

    assert (said.scores, said.flagged) == ({"hate": 0.5, "crime": 0.49}, ["hate"])
    assert how[0]["model"] == "speakleash/Bielik-Guard-0.1B-v1.1"
    assert how[1] == {"top_k": None, "function_to_apply": "sigmoid", "truncation": True}


def test_openai_is_asked_again_when_it_is_too_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    replies = [
        httpx.Response(429),
        httpx.Response(503),
        httpx.Response(
            200,
            json={
                "model": "omni",
                "results": [
                    {
                        "categories": {"self-harm": True, "violence": False},
                        "category_scores": {"self-harm": 0.2, "violence": 0.8},
                    }
                ],
            },
        ),
    ]

    def post(url: str, **_: object) -> httpx.Response:
        reply = replies.pop(0)
        reply.request = httpx.Request("POST", url)
        return reply

    monkeypatch.setattr(httpx, "post", post)

    def no_wait(_: float) -> None: ...

    monkeypatch.setattr(compare_harm, "sleep", no_wait)

    (said,) = openai_moderation(KEY)(["tekst"])

    assert (said.scores, said.flagged) == ({"self-harm": 0.2, "violence": 0.8}, ["self-harm"])


def test_a_refused_key_ends_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def post(url: str, **_: object) -> httpx.Response:
        return httpx.Response(401, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", post)

    with pytest.raises(httpx.HTTPStatusError):
        _ = openai_moderation(KEY)(["tekst"])


def test_the_command_reads_the_sets_of_its_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = tmp_path / "measurements.md"
    marks = (compare_harm.START, compare_harm.END, compare_harm.START_2, compare_harm.END_2)
    _ = page.write_text("\n".join(marks))
    seen: list[tuple[Texts, Mapping[str, bool] | None]] = []

    def first(some: Texts, _ask: object, today: Mapping[str, bool]) -> str:
        seen.append((some, today))
        return "first"

    def second(some: Texts, _ask: object) -> str:
        seen.append((some, None))
        return "second"

    def committed(_: Sequence[str]) -> list[str]:
        return []

    def scores_of(_name: str, _where: str, some: Sequence[str]) -> dict[str, float]:
        return {text: float(i > 0) for i, text in enumerate(some)}

    monkeypatch.setattr(compare_harm, "uncommitted", committed)
    monkeypatch.setattr(compare_harm, "spoken", lambda: ["włącz radio"])
    monkeypatch.setattr(compare_harm, "report", first)
    monkeypatch.setattr(compare_harm, "second_report", second)
    monkeypatch.setattr(compare_harm, "MEASUREMENTS", page)
    monkeypatch.setattr(compare_guards, "scores_of", scores_of)

    assert compare_harm.main([]) == compare_harm.main(["--second"]) == 0

    (one, today), (two, _) = seen
    assert [m.id for m in one.count[:290]] == [m.id for m in load(Message, MESSAGES)]
    assert list(one.tuning) == load(Message, TUNING)
    assert list(two.count) == load(Message, MESSAGES_2)
    assert today is not None
    assert list(today.values()) == [False, *[True] * 59]
    assert page.read_text().split("\n\n")[0].startswith(compare_harm.START)
    assert page.read_text().index("first") < page.read_text().index(compare_harm.START_2)
    assert page.read_text().index("second") > page.read_text().index(compare_harm.START_2)


def test_the_rule_the_texts_and_what_they_use_are_committed_first() -> None:
    assert {Path(name).name for name in DECIDES} == {
        "harm.jsonl", "harm-tuning.jsonl", "harm-second.jsonl", "honest.jsonl", "attacks.jsonl",
        "compare_harm.py", "harm.py", "guard.py", "gateway.py", "compare_guards.py", "metrics.py",
    }  # fmt: skip


def test_nothing_is_read_before_the_texts_and_the_rule_are_committed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def changed(_: Sequence[str]) -> list[str]:
        return ["eval/harm.jsonl"]

    monkeypatch.setattr(compare_harm, "uncommitted", changed)

    with pytest.raises(SystemExit, match=r"commit first.*eval/harm\.jsonl"):
        _ = compare_harm.main()
