"""The drafting plan matches the M1 counts, drafts become golden items unchanged, and the script
spends only when told to, counts what it spent and loses nothing it paid for."""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from anthropic.types import Message

from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation import draft as module
from konsultant_ai.evaluation.draft import (
    PLAN,
    UNANSWERABLE,
    DraftItem,
    cost_usd,
    main,
    to_golden,
)
from konsultant_ai.evaluation.golden import REQUIRED_COUNTS, GoldenItem


def test_the_plan_drafts_every_source_and_exactly_the_m1_counts() -> None:
    assert set(PLAN) == {s.id for s in load_sources(SOURCES)}
    assert sum(pl for pl, _ in PLAN.values()) == REQUIRED_COUNTS[("pl", "answerable")]
    assert sum(en for _, en in PLAN.values()) == REQUIRED_COUNTS[("en", "answerable")]
    assert REQUIRED_COUNTS[("pl", "unanswerable")] == UNANSWERABLE


def test_a_draft_becomes_a_golden_item_with_a_numbered_id() -> None:
    draft = DraftItem(
        document="allianz-ac",
        lang="pl",
        kind="answerable",
        question="Czy AC obejmuje szkodę na parkingu?",
        page=3,
        quote="Odpowiedzialność obejmuje szkody powstałe podczas postoju.",
        answer="Tak, szkody podczas postoju są objęte.",
        topic="zakres",
        note="",
    )

    assert to_golden(draft, 7) == GoldenItem(
        id="q007",
        document="allianz-ac",
        lang="pl",
        kind="answerable",
        question="Czy AC obejmuje szkodę na parkingu?",
        page=3,
        quote="Odpowiedzialność obejmuje szkody powstałe podczas postoju.",
        answer="Tak, szkody podczas postoju są objęte.",
    )


def test_cost_is_priced_per_million_tokens() -> None:
    assert cost_usd(1_000_000, 100_000) == 2.0 + 1.0


QUOTE = "Kradzież pojazdu należy zgłosić policji."


def reply(stop_reason: str, quote: str = QUOTE) -> Message:
    question = {
        "question": "Ukradli mi auto, co teraz?",
        "lang": "pl",
        "page": 1,
        "quote": quote,
        "answer": "Zgłoś to policji.",
        "topic": "kradzież",
    }
    text = json.dumps({"items": [question]}) if stop_reason == "end_turn" else '{"items": ['
    return Message.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": "m",
        "content": [{"type": "text", "text": text}], "stop_reason": stop_reason,
        "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 100},
    })  # fmt: skip


@pytest.fixture
def replies(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Message]:
    """The answers of a fake Claude, in order; the plan has one document and no other questions."""
    queue: list[Message] = []

    class FakeMessages:
        def count_tokens(self, **_: object) -> SimpleNamespace:
            return SimpleNamespace(input_tokens=1000)

        def create(self, **_: object) -> Message:
            return queue.pop(0)

    def fake_client(**_: object) -> SimpleNamespace:
        return SimpleNamespace(messages=FakeMessages())

    (tmp_path / "pzu-auto.pages.json").write_text(json.dumps({"1": QUOTE}))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setattr("anthropic.Anthropic", fake_client)
    monkeypatch.setattr(module, "PLAN", {"pzu-auto": (1, 0)})
    monkeypatch.setattr(module, "CONVERTED", tmp_path)
    monkeypatch.setattr(module, "DRAFTS", tmp_path / "drafts")
    monkeypatch.setattr(module, "RESPONSES", tmp_path / "cache" / "responses.jsonl")
    # The last job asks for unanswerable questions, which have another shape: none here.
    no_items = reply("end_turn").model_dump()
    no_items["content"][0]["text"] = '{"items": []}'
    monkeypatch.setattr(module, "UNANSWERABLE", 0)
    queue.append(Message.model_validate(no_items))
    return queue


def drafts(tmp_path: Path) -> list[dict[str, object]]:
    lines = (tmp_path / "drafts" / "golden-draft.jsonl").read_text(encoding="utf-8").splitlines()
    return [cast(dict[str, object], json.loads(line)) for line in lines]


def test_without_run_nothing_is_bought(replies: list[Message], tmp_path: Path) -> None:
    before = len(replies)

    assert main([]) == 0

    assert len(replies) == before
    assert not (tmp_path / "drafts").exists()


def test_a_failed_attempt_is_retried_and_counted_in_the_cost(
    replies: list[Message], tmp_path: Path
) -> None:
    replies[:0] = [reply("schema_enforcement_failed"), reply("end_turn")]

    assert main(["--run"]) == 0

    assert [d["question"] for d in drafts(tmp_path)] == ["Ukradli mi auto, co teraz?"]
    run = cast(dict[str, object], json.loads((tmp_path / "drafts" / "run.json").read_text()))
    assert (run["input_tokens"], run["output_tokens"]) == (3000, 300)


def test_a_quote_that_is_not_on_its_page_is_flagged(replies: list[Message], tmp_path: Path) -> None:
    replies[:0] = [reply("end_turn", quote="Tego zdania nie ma w dokumencie.")]

    assert main(["--run"]) == 0

    assert [d["quote_check"] for d in drafts(tmp_path)] == ["not found"]


def test_paid_responses_survive_a_draft_that_breaks_the_rules(
    replies: list[Message], tmp_path: Path
) -> None:
    replies[:0] = [reply("end_turn", quote="krótki")]

    with pytest.raises(ValueError, match="quote"):
        main(["--run"])

    assert len((tmp_path / "cache" / "responses.jsonl").read_text().splitlines()) == 2


def test_two_failed_attempts_stop_the_run(replies: list[Message]) -> None:
    replies[:0] = [reply("max_tokens"), reply("max_tokens"), reply("end_turn")]

    with pytest.raises(RuntimeError, match="no usable output after 2 attempts"):
        main(["--run"])
