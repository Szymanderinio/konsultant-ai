"""What LiteLLM really sends and reads, against a small server in the place of the provider."""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import dataclass, field, replace
from typing import cast

import litellm
import pytest
from pydantic import SecretStr

from konsultant_ai.agent.tools import described, open_calls, result
from konsultant_ai.answering.gateway import (
    BIELIK,
    HAIKU,
    SONNET,
    AnswerModel,
    Call,
    GatewayModel,
    Step,
)
from konsultant_ai.answering.prompt import Message

# LiteLLM imports a part of itself at the first call, and Pydantic warns about its types.
pytestmark = pytest.mark.filterwarnings("ignore:Items? .* on TypedDict class:UserWarning")

SENT: list[Message] = [
    {"role": "system", "content": "Answer."},
    {"role": "user", "content": "Ile mam dni?"},
]
WORDS = ['{"sentences":[1],', '"answer":"Masz 7 dni."}']


@dataclass
class Provider:
    """Answers each request with the same lines, and hangs instead of ending when told to."""

    lines: list[bytes]
    hangs: bool = False
    heads: list[str] = field(default_factory=list[str])
    body: dict[str, object] = field(default_factory=dict[str, object])
    asked: asyncio.Event = field(default_factory=asyncio.Event)
    left: asyncio.Event = field(default_factory=asyncio.Event)

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.heads.append((await reader.readuntil(b"\r\n\r\n")).decode().lower())
        length = int(self.heads[-1].split("content-length: ")[1].split("\r\n")[0])
        self.body = cast(dict[str, object], json.loads(await reader.readexactly(length)))
        self.asked.set()
        writer.write(b"HTTP/1.1 200 OK\r\nconnection: close\r\n\r\n" + b"".join(self.lines))
        await writer.drain()
        if self.hangs:
            with suppress(ConnectionResetError):  # the other way in which a client can leave
                assert not await reader.read(1)
            self.left.set()
        writer.close()


@asynccontextmanager
async def running(provider: Provider, model: AnswerModel) -> AsyncGenerator[AnswerModel]:
    server = await asyncio.start_server(provider.answer, "127.0.0.1", 0)
    port = cast(int, server.sockets[0].getsockname()[1])
    try:
        yield replace(model, api_base=f"http://127.0.0.1:{port}")
    finally:
        server.close()


def event(kind: str, **data: object) -> bytes:
    return f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n".encode()


def claude(*words: str) -> list[bytes]:
    message: dict[str, object] = {
        "id": "m", "type": "message", "role": "assistant", "content": [], "model": "claude",
        "stop_reason": None, "stop_sequence": None,
        "usage": {"input_tokens": 1000, "output_tokens": 1},
    }  # fmt: skip
    return [
        event("message_start", message=message),
        event("content_block_start", index=0, content_block={"type": "text", "text": ""}),
        *(
            event("content_block_delta", index=0, delta={"type": "text_delta", "text": word})
            for word in words
        ),
    ]


CLAUDE_ENDS = [
    event("content_block_stop", index=0),
    event(
        "message_delta",
        delta={"stop_reason": "end_turn", "stop_sequence": None},
        usage={"output_tokens": 100},
    ),
    event("message_stop"),
]


@pytest.mark.parametrize(("model", "usd"), [(SONNET, 0.003), (HAIKU, 0.00015)])
async def test_claude_gets_the_shape_and_the_key_and_the_call_has_its_price(
    model: AnswerModel, usd: float
) -> None:
    provider, call = Provider([*claude(*WORDS), *CLAUDE_ENDS]), Call()
    async with running(provider, model) as local:
        asked = GatewayModel(local, SecretStr("a-key")).reply(SENT, call)
        assert "".join([piece async for piece in asked]) == "".join(WORDS)

    assert "x-api-key: a-key" in provider.heads[0]
    assert "tools" not in provider.body  # a tool does not promise that the sentences come first
    assert provider.body["output_config"] == {"effort": "low"}
    shape = json.dumps(provider.body["output_format"])
    assert shape.index('"sentences"') < shape.index('"answer"')
    assert (call.stop, call.tokens_in, call.tokens_out) == ("stop", 1000, 100)
    assert call.usd == pytest.approx(usd)


def claude_thinks_between_its_words() -> list[bytes]:
    empty: list[dict[str, object]] = [
        {"type": "thinking", "thinking": "", "signature": ""},
        {"type": "text", "text": ""},
        {"type": "thinking", "thinking": "", "signature": ""},
        {"type": "tool_use", "id": "t1", "name": "check_policy", "input": {}},
    ]
    filled: list[list[dict[str, object]]] = [
        [
            {"type": "thinking_delta", "thinking": "A"},
            {"type": "signature_delta", "signature": "signed A"},
        ],
        [{"type": "text_delta", "text": "Sprawdzam."}],
        [
            {"type": "thinking_delta", "thinking": "B"},
            {"type": "signature_delta", "signature": "signed B"},
        ],
        [{"type": "input_json_delta", "partial_json": '{"policy_number": "PL-123456"}'}],
    ]
    lines = claude()[:1]
    for index, (block, deltas) in enumerate(zip(empty, filled, strict=True)):
        lines.append(event("content_block_start", index=index, content_block=block))
        lines += [event("content_block_delta", index=index, delta=delta) for delta in deltas]
        lines.append(event("content_block_stop", index=index))
    return [*lines, *CLAUDE_ENDS[1:]]


async def test_a_step_of_the_agent_goes_back_as_it_came() -> None:
    """Claude refuses a history in which its thinking has moved, and LiteLLM 1.114.2 moved it."""
    provider, step = Provider(claude_thinks_between_its_words()), Step()
    tools = described()
    async with running(provider, SONNET) as local:
        model = GatewayModel(local, SecretStr("a-key"))
        assert [word async for word in model.step(SENT, tools, step)] == ["Sprawdzam."]
        [call] = open_calls([step.message])
        after = [*SENT, step.message, result(call, "ok")]
        _ = [word async for word in model.step(after, tools, Step())]

    assert (call.name, call.arguments) == ("check_policy", '{"policy_number": "PL-123456"}')
    assert step.usd == pytest.approx(0.003)
    history = cast(list[dict[str, list[dict[str, object]]]], provider.body["messages"])
    back = history[1]["content"]
    assert [block["type"] for block in back] == ["thinking", "text", "thinking", "tool_use"]
    assert [block.get("signature") for block in back] == ["signed A", None, "signed B", None]


async def test_a_step_is_asked_for_with_the_effort_and_the_limit_of_the_model() -> None:
    provider = Provider(claude_thinks_between_its_words())
    async with running(provider, replace(SONNET, effort="low", max_tokens=1234)) as local:
        model = GatewayModel(local, SecretStr("a-key"))
        _ = [word async for word in model.step(SENT, described(), Step())]
    assert provider.body["max_tokens"] == 1234
    assert provider.body["output_config"] == {"effort": "low"}


@pytest.mark.parametrize("step", [False, True])
async def test_a_reply_that_is_no_longer_wanted_closes_the_connection(
    step: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    held: list[object] = []  # a stream that nobody holds is closed by Python, by chance in time
    ask = litellm.acompletion

    async def acompletion(**sent: object) -> object:
        held.append(await ask(**sent))
        return held[0]

    monkeypatch.setattr(litellm, "acompletion", acompletion)
    provider = Provider(claude(*WORDS), hangs=True)
    async with running(provider, SONNET) as local:
        model = GatewayModel(local, SecretStr("a-key"))
        words = model.step(SENT, described(), Step()) if step else model.reply(SENT, Call())
        async with aclosing(words) as pieces:
            assert await anext(pieces) == WORDS[0]
        _ = await asyncio.wait_for(provider.left.wait(), 2)


async def test_the_first_words_may_be_read_by_a_task_of_their_own() -> None:
    """`POST /answers` does so, to wait for the check of the question next to them."""
    provider = Provider([*claude(*WORDS), *CLAUDE_ENDS])
    async with running(provider, SONNET) as local:
        words = GatewayModel(local, SecretStr("a-key")).reply(SENT, Call())
        first = await asyncio.ensure_future(anext(words))
        assert [first, *[piece async for piece in words]] == WORDS


async def test_that_task_can_be_stopped_before_the_first_word() -> None:
    provider = Provider([], hangs=True)
    async with running(provider, SONNET) as local:
        words = GatewayModel(local, SecretStr("a-key")).reply(SENT, Call())
        first = asyncio.ensure_future(anext(words))
        _ = await asyncio.wait_for(provider.asked.wait(), 5)
        _ = first.cancel()
        _ = await asyncio.gather(first, return_exceptions=True)
        _ = await asyncio.wait_for(provider.left.wait(), 2)


async def test_the_local_model_is_told_how_long_a_prompt_and_a_reply_may_be() -> None:
    lines = [
        {
            "model": BIELIK.name.split("/", 1)[1],
            "message": {"role": "assistant", "content": word},
            "done": False,
        }
        for word in WORDS
    ]
    end = {
        "model": BIELIK.name.split("/", 1)[1],
        "message": {"role": "assistant", "content": ""},
        "done": True, "done_reason": "stop", "prompt_eval_count": 1000, "eval_count": 100,
    }  # fmt: skip
    provider = Provider([json.dumps(line).encode() + b"\n" for line in [*lines, end]])
    async with running(provider, replace(BIELIK, temperature=0)) as local:
        asked = GatewayModel(local).reply(SENT, Call())
        assert "".join([piece async for piece in asked]) == "".join(WORDS)

    # A question about the model after its reply would block the event loop, this test included.
    assert [head.split()[1] for head in provider.heads] == ["/api/chat"]
    options = cast(dict[str, object], provider.body["options"])
    assert (options["num_ctx"], options["num_predict"], options["temperature"]) == (16_384, 600, 0)
    assert list(cast(dict[str, dict[str, object]], provider.body["format"])["properties"]) == [
        "sentences",
        "answer",
    ]
