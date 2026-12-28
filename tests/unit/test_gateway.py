"""What LiteLLM really sends and reads, against a small server in the place of the provider."""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import cast

import litellm
import pytest
from pydantic import SecretStr

from konsultant_ai.answering.gateway import (
    BIELIK,
    HAIKU,
    SONNET,
    AnswerModel,
    Call,
    GatewayModel,
    reply_pieces,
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
    left: asyncio.Event = field(default_factory=asyncio.Event)

    async def answer(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.heads.append((await reader.readuntil(b"\r\n\r\n")).decode().lower())
        length = int(self.heads[-1].split("content-length: ")[1].split("\r\n")[0])
        self.body = cast(dict[str, object], json.loads(await reader.readexactly(length)))
        writer.write(b"HTTP/1.1 200 OK\r\nconnection: close\r\n\r\n" + b"".join(self.lines))
        await writer.drain()
        if self.hangs and not await reader.read(1):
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


async def test_a_reply_that_is_no_longer_wanted_closes_the_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    held: list[object] = []  # a stream that nobody holds is closed by Python, by chance in time
    ask = litellm.acompletion

    async def acompletion(**sent: object) -> object:
        held.append(await ask(**sent))
        return held[0]

    monkeypatch.setattr(litellm, "acompletion", acompletion)
    provider = Provider(claude(*WORDS), hangs=True)
    async with running(provider, SONNET) as local:
        async with aclosing(reply_pieces(local, SENT, SecretStr("a-key"), Call())) as pieces:
            assert await anext(pieces) == WORDS[0]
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
    async with running(provider, BIELIK) as local:
        asked = GatewayModel(local).reply(SENT, Call())
        assert "".join([piece async for piece in asked]) == "".join(WORDS)

    # A question about the model after its reply would block the event loop, this test included.
    assert [head.split()[1] for head in provider.heads] == ["/api/chat"]
    options = cast(dict[str, object], provider.body["options"])
    assert (options["num_ctx"], options["num_predict"]) == (16_384, 600)
    assert list(cast(dict[str, dict[str, object]], provider.body["format"])["properties"]) == [
        "sentences",
        "answer",
    ]
