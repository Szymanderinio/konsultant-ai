"""The two health endpoints over HTTP: liveness never touches a dependency, readiness does."""

import asyncio
import time
from typing import final

import httpx
import pytest
import redis.asyncio as aioredis

from konsultant_ai.api.app import create_app
from konsultant_ai.config import Settings
from konsultant_ai.health.runner import HealthReport


@final
class CountingProbe:
    def __init__(self, name: str, error: Exception | None = None) -> None:
        self.name: str = name
        self.error: Exception | None = error
        self.calls: int = 0

    async def check(self) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error


def client_for(*probes: CountingProbe) -> httpx.AsyncClient:
    app = create_app(Settings(probe_timeout_s=0.5), probes=list(probes))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_liveness_is_ok_even_when_every_dependency_is_down() -> None:
    probe = CountingProbe("qdrant", ConnectionError())

    async with client_for(probe) as client:
        resp = await client.get("/health/live")

    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
    assert probe.calls == 0, "liveness must not call dependencies"


async def test_readiness_is_200_when_all_dependencies_answer() -> None:
    async with client_for(CountingProbe("qdrant"), CountingProbe("redis")) as client:
        resp = await client.get("/health/ready")

    assert resp.status_code == 200
    report = HealthReport.model_validate_json(resp.content)
    assert report.status == "ok"
    assert [p.name for p in report.probes] == ["qdrant", "redis"]


async def test_readiness_is_503_with_the_failing_dependency_named() -> None:
    probes = (CountingProbe("qdrant"), CountingProbe("postgres", OSError("password=x")))

    async with client_for(*probes) as client:
        resp = await client.get("/health/ready")

    assert resp.status_code == 503
    report = HealthReport.model_validate_json(resp.content)
    assert report.status == "degraded"
    assert {p.name: p.status for p in report.probes} == {"qdrant": "ok", "postgres": "down"}
    assert "password" not in resp.text


@pytest.mark.parametrize("path", ["/health/live", "/health/ready"])
async def test_health_responses_are_not_cached(path: str) -> None:
    async with client_for(CountingProbe("redis")) as client:
        resp = await client.get(path)

    assert resp.headers["cache-control"] == "no-store"


@final
class HangingProbe:
    name: str = "qdrant"

    async def check(self) -> None:
        await asyncio.sleep(60)


async def test_readiness_deadline_comes_from_settings() -> None:
    app = create_app(Settings(probe_timeout_s=0.1), probes=[HangingProbe()])
    transport = httpx.ASGITransport(app=app)
    start = time.perf_counter()

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/health/ready")

    assert time.perf_counter() - start < 1.0
    assert resp.status_code == 503
    assert HealthReport.model_validate_json(resp.content).probes[0].status == "timeout"


async def test_readiness_without_probes_is_503_not_a_crash() -> None:
    async with client_for() as client:
        resp = await client.get("/health/ready")

    assert resp.status_code == 503
    assert HealthReport.model_validate_json(resp.content).status == "degraded"


@final
class FakeRedis:
    def __init__(self) -> None:
        self.closed: bool = False

    async def aclose(self) -> None:
        self.closed = True


async def test_lifespan_closes_the_redis_client_on_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeRedis()

    def from_url(*_args: object, **_kwargs: object) -> FakeRedis:
        return fake

    monkeypatch.setattr(aioredis.Redis, "from_url", from_url)
    app = create_app(Settings())

    async with app.router.lifespan_context(app):
        assert not fake.closed

    assert fake.closed
