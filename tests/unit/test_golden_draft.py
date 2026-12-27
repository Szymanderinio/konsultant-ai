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
    ANSWERABLE_SCHEMA,
    MAX_TOKENS,
    MODEL,
    PLAN,
    SYSTEM,
    UNANSWERABLE,
    UNANSWERABLE_SCHEMA,
    DraftItem,
    cost_usd,
    main,
    to_golden,
)
from konsultant_ai.evaluation.golden import REQUIRED_COUNTS, GoldenItem

WRITTEN_BY_HAND = 6  # the questions about tables, which the drafting model could not see (M3)


def test_the_plan_drafts_every_source_and_the_counts_without_the_ones_written_by_hand() -> None:
    assert set(PLAN) == {s.id for s in load_sources(SOURCES)}
    drafted = REQUIRED_COUNTS[("pl", "answerable")] - WRITTEN_BY_HAND
    assert sum(pl for pl, _ in PLAN.values()) == drafted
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


QUESTION: dict[str, object] = {
    "question": "Ukradli mi auto, co teraz?",
    "lang": "pl",
    "page": 1,
    "quote": QUOTE,
    "answer": "Zgłoś to policji.",
    "topic": "kradzież",
}


def reply(stop_reason: str, items: list[dict[str, object]] | None = None) -> Message:
    whole = json.dumps({"items": [QUESTION] if items is None else items})
    text = whole if stop_reason == "end_turn" else '{"items": ['
    return Message.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": "m",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": text},
        ],
        "stop_reason": stop_reason,
        "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 100},
    })  # fmt: skip


class FakeClaude:
    """Answers with `replies` in order and remembers every request a real run would pay for."""

    def __init__(self) -> None:
        self.replies: list[Message] = []
        self.requests: list[dict[str, object]] = []
        self.counted: list[dict[str, object]] = []
        self.api_key: str = ""

    def count_tokens(self, **request: object) -> SimpleNamespace:
        self.counted.append(request)
        return SimpleNamespace(input_tokens=1000)

    def create(self, **request: object) -> Message:
        self.requests.append(request)
        return self.replies.pop(0)


@pytest.fixture
def claude(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeClaude:
    """A plan of one document. The last job asks for unanswerable questions: no items here."""
    fake = FakeClaude()

    def client(*, api_key: str) -> SimpleNamespace:
        fake.api_key = api_key
        return SimpleNamespace(messages=fake)

    (tmp_path / "pzu-auto.pages.json").write_text(json.dumps({"1": QUOTE}))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    monkeypatch.setattr("anthropic.Anthropic", client)
    monkeypatch.setattr(module, "PLAN", {"pzu-auto": (1, 0)})
    monkeypatch.setattr(module, "CONVERTED", tmp_path)
    monkeypatch.setattr(module, "DRAFTS", tmp_path / "eval" / "drafts")
    monkeypatch.setattr(module, "RESPONSES", tmp_path / "data" / "cache" / "responses.jsonl")
    fake.replies.append(reply("end_turn", items=[]))
    return fake


def drafts(tmp_path: Path) -> list[dict[str, object]]:
    lines = (
        (tmp_path / "eval" / "drafts" / "golden-draft.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    return [cast(dict[str, object], json.loads(line)) for line in lines]


def run_info(tmp_path: Path) -> dict[str, object]:
    text = (tmp_path / "eval" / "drafts" / "run.json").read_text()
    return cast(dict[str, object], json.loads(text))


def test_without_run_the_cost_is_printed_and_nothing_is_bought(
    claude: FakeClaude, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([]) == 0

    assert "estimate: 0.25 USD" in capsys.readouterr().out
    assert claude.requests == []
    assert not (tmp_path / "eval").exists()


def test_without_a_key_the_script_says_so_and_calls_nobody(
    claude: FakeClaude, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")

    assert main(["--run"]) == 1

    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err
    assert claude.counted == claude.requests == []


def test_what_is_bought_is_what_was_counted_with_the_rules_the_pages_and_the_schema(
    claude: FakeClaude,
) -> None:
    claude.replies[:0] = [reply("end_turn")]

    assert main(["--run"]) == 0

    document, not_covered = claude.requests
    assert claude.counted == [{key: document[key] for key in ("model", "system", "messages")}]
    assert claude.api_key == "not-a-real-key"
    for request, schema, text in [
        (document, ANSWERABLE_SCHEMA, f"[strona 1]\n{QUOTE}"),
        (not_covered, UNANSWERABLE_SCHEMA, "(PZU, ac)"),
    ]:
        assert (request["model"], request["max_tokens"]) == (MODEL, MAX_TOKENS)
        assert request["system"] == SYSTEM
        assert request["output_config"] == {"format": {"type": "json_schema", "schema": schema}}
        [message] = cast(list[dict[str, str]], request["messages"])
        assert message["role"] == "user"
        assert text in message["content"]


@pytest.mark.parametrize("schema", [ANSWERABLE_SCHEMA, UNANSWERABLE_SCHEMA])
def test_the_schema_requires_every_field_and_allows_no_other(schema: dict[str, object]) -> None:
    # Claude's structured outputs refuse an object without `additionalProperties: false`; a field
    # that is not required can be missing from a paid answer.
    items = cast(dict[str, dict[str, dict[str, object]]], schema["properties"])["items"]["items"]
    for level in (schema, items):
        assert level["type"] == "object"
        assert level["additionalProperties"] is False
        assert level["required"] == list(cast(dict[str, object], level["properties"]))


def test_a_question_the_documents_do_not_answer_keeps_the_reason_and_no_evidence(
    claude: FakeClaude, tmp_path: Path
) -> None:
    not_covered: dict[str, object] = {
        "question": "Ile kosztuje polisa?",
        "answer": "Nie wiem, przekażę sprawę konsultantowi.",
        "why_not_covered": "brak cennika",
        "topic": "cena",
    }
    claude.replies[:] = [reply("end_turn", items=[]), reply("end_turn", items=[not_covered])]

    assert main(["--run"]) == 0

    [draft] = drafts(tmp_path)
    assert (draft["id"], draft["kind"], draft["lang"]) == ("q001", "unanswerable", "pl")
    assert (draft["document"], draft["page"], draft["quote"]) == (None, None, None)
    assert (draft["note"], draft["topic"]) == ("brak cennika", "cena")


def test_a_failed_attempt_is_retried_and_counted_in_the_cost(
    claude: FakeClaude, tmp_path: Path
) -> None:
    claude.replies[:0] = [reply("schema_enforcement_failed"), reply("end_turn")]

    assert main(["--run"]) == 0

    [draft] = drafts(tmp_path)
    assert (draft["question"], draft["quote_check"]) == ("Ukradli mi auto, co teraz?", "ok")
    run = run_info(tmp_path)
    assert (run["input_tokens"], run["output_tokens"], run["cost_usd"]) == (3000, 300, 0.009)


def test_a_quote_that_is_not_on_its_page_is_flagged(claude: FakeClaude, tmp_path: Path) -> None:
    made_up = {**QUESTION, "quote": "Tego zdania nie ma w dokumencie."}
    claude.replies[:0] = [reply("end_turn", items=[made_up])]

    assert main(["--run"]) == 0

    assert [d["quote_check"] for d in drafts(tmp_path)] == ["not found"]
    assert run_info(tmp_path)["quotes_not_found"] == 1


def test_paid_responses_survive_a_draft_that_breaks_the_rules(
    claude: FakeClaude, tmp_path: Path
) -> None:
    claude.replies[:0] = [reply("end_turn", items=[{**QUESTION, "quote": "krótki"}])]

    with pytest.raises(ValueError, match="quote"):
        main(["--run"])

    saved = tmp_path / "data" / "cache" / "responses.jsonl"
    assert len(saved.read_text().splitlines()) == 2


def test_two_failed_attempts_stop_the_run(claude: FakeClaude) -> None:
    claude.replies[:0] = [reply("max_tokens"), reply("max_tokens"), reply("end_turn")]

    with pytest.raises(RuntimeError, match="no usable output after 2 attempts"):
        main(["--run"])
