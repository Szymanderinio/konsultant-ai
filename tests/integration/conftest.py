import asyncio
from collections.abc import AsyncGenerator
from typing import cast

import pytest


@pytest.fixture
async def silent_server() -> AsyncGenerator[str]:
    """A TCP server on a free loopback port that accepts connections and never replies."""
    held: list[asyncio.StreamWriter] = []

    async def hold(_reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        held.append(writer)

    server = await asyncio.start_server(hold, "127.0.0.1", 0)
    sockname = cast(tuple[str, int], server.sockets[0].getsockname())
    try:
        yield f"{sockname[0]}:{sockname[1]}"
    finally:
        for writer in held:
            writer.close()
        server.close()
        await server.wait_closed()
