"""One probe per dependency. A probe returns when the dependency answers and raises otherwise.

Every probe uses an async client: a blocking call here would stall the event loop, and then no
deadline could fire (the runner's timeout needs the loop to get control back).
"""

from typing import Protocol, final

import httpx
import psycopg
import redis.asyncio as aioredis


class Probe(Protocol):
    @property
    def name(self) -> str: ...

    async def check(self) -> None: ...


@final
class QdrantProbe:
    name: str = "qdrant"

    def __init__(self, http: httpx.AsyncClient, base_url: str) -> None:
        self._http = http
        self._url = f"{base_url.rstrip('/')}/readyz"

    async def check(self) -> None:
        resp = await self._http.get(self._url)
        _ = resp.raise_for_status()


@final
class RedisProbe:
    name: str = "redis"

    def __init__(self, client: aioredis.Redis) -> None:
        self._client = client

    async def check(self) -> None:
        if not await self._client.ping():  # pyright: ignore[reportUnknownMemberType]
            raise ConnectionError("redis did not answer PING")


@final
class PostgresProbe:
    """Opens a fresh connection per check: readiness also proves that new connections work."""

    name: str = "postgres"

    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    async def check(self) -> None:
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            _ = await conn.execute("SELECT 1")
