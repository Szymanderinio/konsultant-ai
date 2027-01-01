"""The FastAPI app factory.

The lifespan builds the real probes, the answerer and the agent from `Settings`, puts them on
`app.state` for the routes (`get_probes`, `get_answerer`, `get_agent`), and closes their clients on
shutdown. It loads the models of the search first, so the API takes its first request when it can
answer it. Tests replace a part with `app.dependency_overrides`, and the models with
`open_answerer`.
Run: `make dev`, which adds the models of the search.
"""

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import httpx
import redis.asyncio as aioredis
from fastapi import FastAPI

from konsultant_ai.agent.agent import open_agent
from konsultant_ai.answering.answer import Answerer
from konsultant_ai.answering.gateway import SONNET, GatewayModel
from konsultant_ai.api.answers import build_answers_router, open_answerer
from konsultant_ai.api.conversations import build_conversations_router
from konsultant_ai.api.health import build_health_router
from konsultant_ai.config import Settings
from konsultant_ai.health.probes import PostgresProbe, Probe, QdrantProbe, RedisProbe

type OpenAnswerer = Callable[[Settings], AbstractAsyncContextManager[Answerer]]


def create_app(
    settings: Settings | None = None, open_answerer: OpenAnswerer = open_answerer
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        # from_url forwards **kwargs to the connection pool, which redis-py leaves untyped.
        redis_client = aioredis.Redis.from_url(  # pyright: ignore[reportUnknownMemberType]
            settings.redis_url.get_secret_value()
        )
        async with (
            httpx.AsyncClient() as http,
            open_answerer(settings) as answerer,
            open_agent(
                settings.postgres_dsn.get_secret_value(),
                GatewayModel(SONNET, settings.anthropic_api_key),
                answerer,
                answerer.insurers,
                answerer.traces,
                guard=answerer.guard,
                harm=answerer.harm,
            ) as agent,
        ):
            probes: list[Probe] = [
                QdrantProbe(http, settings.qdrant_url),
                RedisProbe(redis_client),
                PostgresProbe(settings.postgres_dsn.get_secret_value()),
            ]
            app.state.probes = probes
            app.state.answerer = answerer
            app.state.agent = agent
            try:
                yield
            finally:
                app.state.probes = []
                await redis_client.aclose()

    app = FastAPI(title="konsultant-ai", lifespan=lifespan)
    app.include_router(build_health_router(settings.probe_timeout_s))
    app.include_router(build_answers_router())
    app.include_router(build_conversations_router())
    return app
