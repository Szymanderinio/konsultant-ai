"""The FastAPI app factory.

`create_app(probes=...)` takes the probes from the caller (tests); without them the lifespan
builds real ones from `Settings` and closes their clients on shutdown.
Run: `uv run uvicorn konsultant_ai.api.app:create_app --factory`.
"""

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager

import httpx
import redis.asyncio as aioredis
from fastapi import FastAPI

from konsultant_ai.api.health import build_health_router
from konsultant_ai.config import Settings
from konsultant_ai.health.probes import PostgresProbe, Probe, QdrantProbe, RedisProbe


def create_app(settings: Settings | None = None, probes: Sequence[Probe] | None = None) -> FastAPI:
    settings = settings or Settings()
    live_probes: list[Probe] = list(probes or [])

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        if probes is not None:
            yield
            return
        # from_url forwards **kwargs to the connection pool, which redis-py leaves untyped.
        redis_client = aioredis.Redis.from_url(  # pyright: ignore[reportUnknownMemberType]
            settings.redis_url.get_secret_value()
        )
        async with httpx.AsyncClient() as http:
            live_probes[:] = [
                QdrantProbe(http, settings.qdrant_url),
                RedisProbe(redis_client),
                PostgresProbe(settings.postgres_dsn.get_secret_value()),
            ]
            try:
                yield
            finally:
                live_probes.clear()
                await redis_client.aclose()

    app = FastAPI(title="konsultant-ai", lifespan=lifespan)
    app.include_router(build_health_router(lambda: live_probes, settings.probe_timeout_s))
    return app
