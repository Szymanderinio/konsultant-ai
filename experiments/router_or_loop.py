"""A model that breaks off before the customer has seen a word: LiteLLM's router or our own loop?

    uv run python -m experiments.router_or_loop

Two fake models on this machine speak the protocol of OpenAI. The first one breaks its connection
after a number of pieces, all of them sentence numbers that the customer does not see; the second
one is well. The question is who gets the answer of the second one (decision 0019). Free.
"""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable

import litellm
from langfuse import Langfuse
from pydantic import SecretStr

from konsultant_ai.answering.answer import Answerer
from konsultant_ai.answering.gateway import AnswerModel, GatewayModel
from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.retrieval.chunking import Chunk

PIECES = ['{"sentences":', "[1],", '"answer":"Masz ', '7 dni."}']
FIRST, BACKUP = 8771, 8772

type Handler = Callable[[asyncio.StreamReader, asyncio.StreamWriter], Awaitable[None]]


class Search:
    async def chunks(self, question: str, documents: set[str]) -> list[Chunk]:
        found = Chunk("oc-ustawa", "Masz 7 dni na zgłoszenie szkody.", "", ((0, 3),))
        return [found] if question and documents else []


def event(text: str, end: str | None = None) -> bytes:
    delta = {"role": "assistant", "content": text}
    chunk = {
        "id": "x",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "fake",
        "choices": [{"index": 0, "delta": delta, "finish_reason": end}],
    }
    return _framed(f"data: {json.dumps(chunk)}\n\n".encode())


def _framed(data: bytes) -> bytes:
    return f"{len(data):x}\r\n".encode() + data + b"\r\n"


def fake_model(breaks_after: int | None) -> Handler:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode().lower()
        _ = await reader.readexactly(int(head.split("content-length: ")[1].split("\r\n")[0]))
        if breaks_after == 0:
            writer.write(b"HTTP/1.1 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n")
        else:
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                + b"Transfer-Encoding: chunked\r\n\r\n"
            )
            for piece in PIECES[:breaks_after]:
                writer.write(event(piece))
                await writer.drain()
                await asyncio.sleep(0.05)
            if breaks_after is not None:
                writer.transport.abort()
                return
            writer.write(event("", "stop") + _framed(b"data: [DONE]\n\n") + b"0\r\n\r\n")
        await writer.drain()
        writer.close()

    return handle


async def through_router(continuation: bool) -> str:
    def entry(name: str, port: int) -> dict[str, object]:
        base = f"http://127.0.0.1:{port}/v1"
        params = {"model": "openai/fake", "api_key": "x", "api_base": base, "max_retries": 0}
        return {"model_name": name, "litellm_params": params}

    router = litellm.Router(
        model_list=[entry("first", FIRST), entry("backup", BACKUP)],
        fallbacks=[{"first": ["backup"]}],
        num_retries=0,
        enable_mid_stream_fallback_continuation=continuation,
    )
    text = ""
    try:
        stream = await router.acompletion(
            model="first", stream=True, messages=[{"role": "user", "content": "?"}]
        )
        async for chunk in stream:
            text += chunk.choices[0].delta.content or ""
    except Exception as error:
        return f"{type(error).__name__} after {text!r}"
    return text


async def through_loop() -> str:
    models = [
        GatewayModel(
            AnswerModel("openai/fake", 5, api_base=f"http://127.0.0.1:{port}/v1"), SecretStr("x")
        )
        for port in (FIRST, BACKUP)
    ]
    # Not secrets: Langfuse wants some key even when it records nothing.
    silent = Langfuse(public_key="none", secret_key="none", tracing_enabled=False)  # noqa: S106
    answerer = Answerer(Search(), models, load_sources(SOURCES), silent)
    return ", ".join([type(e).__name__ async for e in answerer.answer("Ile mam dni?", "PZU")])


async def main() -> None:
    logging.disable(logging.CRITICAL)
    backup = await asyncio.start_server(fake_model(None), "127.0.0.1", BACKUP)
    async with backup:
        for breaks_after in (0, 1, 2):
            first = await asyncio.start_server(fake_model(breaks_after), "127.0.0.1", FIRST)
            async with first:
                print(f"the first model breaks off after {breaks_after} pieces")
                print(f"  router: {await through_router(continuation=False)}")
                print(f"  router, continuation on: {await through_router(continuation=True)}")
                print(f"  our loop: {await through_loop()}")


if __name__ == "__main__":
    asyncio.run(main())
