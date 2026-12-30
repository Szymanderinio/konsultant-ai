"""The batch: the request that LiteLLM sends, half the price, each reply with its question."""

from collections.abc import AsyncGenerator
from dataclasses import replace
from typing import Self, cast

import pytest
from anthropic.types.messages import MessageBatch, MessageBatchIndividualResponse
from anthropic.types.messages.batch_create_params import Request
from litellm.types.utils import CallTypes  # pyright: ignore[reportMissingTypeStubs]
from litellm.utils import return_raw_request
from pydantic import SecretStr

from konsultant_ai.answering.gateway import BIELIK, SONNET, AnswerModel
from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Reply
from konsultant_ai.evaluation import batch
from konsultant_ai.evaluation.batch import BatchError, finished, params

# Pydantic warns about types inside the SDK and LiteLLM that we do not use.
pytestmark = pytest.mark.filterwarnings("ignore:.*`ReadOnly` qualifier:UserWarning")

CREATED: list[list[Request]] = []  # what the last client was given
SENT: list[Message] = [
    {"role": "system", "content": "The rules."},
    {"role": "user", "content": "The question."},
]


def test_the_model_reads_the_same_as_through_litellm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "none")
    schema = {"name": "reply", "schema": Reply.model_json_schema(), "strict": True}
    raw = cast(
        dict[str, object],
        cast(
            object,
            return_raw_request(
                endpoint=CallTypes.completion,
                kwargs={
                    "model": SONNET.name,
                    "messages": SENT,
                    "response_format": {"type": "json_schema", "json_schema": schema},
                    "reasoning_effort": SONNET.effort,
                    "max_tokens": SONNET.max_tokens,
                },
            ),
        ),
    )
    assert not raw["error"], raw
    theirs = cast(dict[str, object], raw["raw_request_body"])
    ours: dict[str, object] = dict(params(SONNET, SENT, Reply))
    form = cast(dict[str, object], theirs["output_format"])
    assert (ours["model"], ours["max_tokens"]) == (theirs["model"], theirs["max_tokens"])
    assert [{"type": "text", "text": ours["system"]}] == theirs["system"]
    asked = [{"role": "user", "content": [{"type": "text", "text": SENT[1]["content"]}]}]
    assert (ours["messages"], theirs["messages"]) == ([SENT[1]], asked)
    assert cast(dict[str, object], theirs["thinking"])["type"] == "adaptive"
    assert ours["output_config"] == {
        "effort": cast(dict[str, object], theirs["output_config"])["effort"],
        "format": {"type": "json_schema", "schema": form["schema"]},
    }


@pytest.mark.parametrize("model", [BIELIK, replace(SONNET, thinking=False)])
def test_a_model_that_a_batch_would_ask_in_another_way_is_refused(model: AnswerModel) -> None:
    with pytest.raises(BatchError):
        _ = params(model, SENT, Reply)


def result(name: str, kind: str = "succeeded") -> MessageBatchIndividualResponse:
    thought = {"type": "thinking", "thinking": "", "signature": "s"}
    message = {
        "model": "claude-sonnet-5-6",
        "content": [thought, {"type": "text", "text": f"reply to {name}"}],
        "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000},
    }
    body = {"type": kind, **({"message": message} if kind == "succeeded" else {})}
    return MessageBatchIndividualResponse.construct(custom_id=name, result=body)


def client(results: list[MessageBatchIndividualResponse], polls: int) -> type:
    """Stands in for the SDK: in progress for `polls` looks, then ended."""

    class Batches:
        left: int = polls

        def _now(self) -> MessageBatch:
            state = "in_progress" if self.left else "ended"
            return MessageBatch.model_construct(id="msgbatch_1", processing_status=state)

        async def create(self, requests: list[Request]) -> MessageBatch:
            CREATED[:] = [requests]
            return self._now()

        async def retrieve(self, _id: str) -> MessageBatch:
            self.left -= 1
            return self._now()

        async def results(self, _id: str) -> AsyncGenerator[MessageBatchIndividualResponse]:
            assert not self.left, "read before the end"

            async def each() -> AsyncGenerator[MessageBatchIndividualResponse]:
                for one in results:
                    yield one

            return each()

    class Client:
        def __init__(self, api_key: str) -> None:
            assert api_key == "key"
            self.messages: object = type("Messages", (), {"batches": Batches()})()

        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_: object) -> None:
            return None

    return Client


async def test_the_replies_come_by_their_ids_and_cost_half(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = client([result("q002"), result("q001")], polls=2)
    monkeypatch.setattr(batch, "AsyncAnthropic", fake)
    monkeypatch.setattr(batch, "EVERY_S", 0)
    done = await finished(SONNET, {"q001": SENT, "q002": SENT}, Reply, SecretStr("key"))
    assert done["q001"].raw == "reply to q001"
    # 1 M tokens in for 2 USD and 0.1 M out for 1 USD, by the price list of 2026-12-30
    assert done["q001"].usd == pytest.approx((2.0 + 1.0) / 2)


async def test_a_request_that_expired_has_no_reply(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = client([result("q001"), result("q002", "expired")], polls=0)
    monkeypatch.setattr(batch, "AsyncAnthropic", fake)
    done = await finished(SONNET, {"q001": SENT, "q002": SENT}, Reply, SecretStr("key"))
    assert list(done) == ["q001"]


async def test_each_request_has_its_own_question(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = client([result("q001"), result("q002")], polls=0)
    monkeypatch.setattr(batch, "AsyncAnthropic", fake)
    other: list[Message] = [SENT[0], {"role": "user", "content": "Another question."}]
    _ = await finished(SONNET, {"q001": SENT, "q002": other}, Reply, SecretStr("key"))
    [sent] = CREATED
    assert [(one["custom_id"], one["params"]["messages"]) for one in sent] == [
        ("q001", [SENT[1]]),
        ("q002", [other[1]]),
    ]
