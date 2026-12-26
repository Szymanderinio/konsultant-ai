"""The probes against fake transports: an answer that is not "ready" must count as down."""

from typing import cast, final

import httpx
import pytest
import redis.asyncio as aioredis

from konsultant_ai.health.probes import QdrantProbe, RedisProbe
from konsultant_ai.health.runner import run_probes


def qdrant_answering(status_code: int) -> tuple[QdrantProbe, list[str]]:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(status_code, text="not ready" if status_code >= 400 else "ok")

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return QdrantProbe(http, "http://qdrant:6333/"), seen


async def test_qdrant_ready_answer_is_ok_and_hits_readyz() -> None:
    probe, seen = qdrant_answering(200)

    report = await run_probes([probe], timeout_s=1.0)

    assert report.probes[0].status == "ok"
    assert seen == ["http://qdrant:6333/readyz"]


@pytest.mark.parametrize("status_code", [500, 503])
async def test_qdrant_answering_not_ready_is_down(status_code: int) -> None:
    probe, _ = qdrant_answering(status_code)

    report = await run_probes([probe], timeout_s=1.0)

    assert report.probes[0].status == "down"
    assert report.probes[0].error == "HTTPStatusError"


@final
class DeafRedis:
    async def ping(self) -> bool:
        return False


async def test_redis_without_an_answer_to_ping_is_down() -> None:
    probe = RedisProbe(cast(aioredis.Redis, cast(object, DeafRedis())))

    report = await run_probes([probe], timeout_s=1.0)

    assert (report.probes[0].status, report.probes[0].error) == ("down", "ConnectionError")
