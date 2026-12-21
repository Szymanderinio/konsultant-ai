"""The FastAPI app factory.

The lifespan builds the real probes from `Settings`, puts them on `app.state` for the readiness
route (`get_probes`), and closes their clients on shutdown. Tests replace the probes with
`app.dependency_overrides[get_probes]`.
Run: `uv run uvicorn konsultant_ai.api.app:create_app --factory`.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
import redis.asyncio as aioredis
from fastapi import FastAPI

from konsultant_ai.api.health import build_health_router
from konsultant_ai.config import Settings
from konsultant_ai.health.probes import PostgresProbe, Probe, QdrantProbe, RedisProbe


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        # from_url forwards **kwargs to the connection pool, which redis-py leaves untyped.
        redis_client = aioredis.Redis.from_url(  # pyright: ignore[reportUnknownMemberType]
            settings.redis_url.get_secret_value()
        )
        async with httpx.AsyncClient() as http:
            probes: list[Probe] = [
                QdrantProbe(http, settings.qdrant_url),
                RedisProbe(redis_client),
                PostgresProbe(settings.postgres_dsn.get_secret_value()),
            ]
            app.state.probes = probes
            try:
                yield
            finally:
                app.state.probes = []
                await redis_client.aclose()

    app = FastAPI(title="konsultant-ai", lifespan=lifespan)
    app.include_router(build_health_router(settings.probe_timeout_s))
    return app
