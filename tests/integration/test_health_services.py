"""Readiness against the real services from compose.yaml (`make up` first).

The unit tests prove the runner's rules with fakes; these prove the real clients keep them: each
one answers the real service, and each one gives control back to the event loop while it waits,
so a deadline can stop it (a blocking client would hang here instead of timing out).
"""

import time

import httpx
import pytest
import redis.asyncio as aioredis

from konsultant_ai.api.app import create_app
from konsultant_ai.config import Settings
from konsultant_ai.health.probes import PostgresProbe, Probe, QdrantProbe, RedisProbe
from konsultant_ai.health.runner import HealthReport, run_probes
from tests.fakes import no_answerer

pytestmark = pytest.mark.integration

# Port 9 (discard) on loopback: nothing listens, so connecting fails fast with "refused".
CLOSED = "127.0.0.1:9"


async def test_ready_is_ok_against_the_compose_services() -> None:
    app = create_app(Settings(), no_answerer)
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        resp = await client.get("/health/ready")

    report = HealthReport.model_validate_json(resp.content)
    assert resp.status_code == 200, report
    assert {p.name: p.status for p in report.probes} == {
        "qdrant": "ok",
        "redis": "ok",
        "postgres": "ok",
    }


async def test_each_real_client_reports_a_refused_connection_as_down() -> None:
    redis_client = aioredis.Redis.from_url(f"redis://{CLOSED}/0")  # pyright: ignore[reportUnknownMemberType]
    async with httpx.AsyncClient() as http:
        probes: list[Probe] = [
            QdrantProbe(http, f"http://{CLOSED}"),
            RedisProbe(redis_client),
            PostgresProbe(f"postgresql://u:p@{CLOSED}/db"),
        ]
        report = await run_probes(probes, timeout_s=5.0)
    await redis_client.aclose()

    assert {p.name: p.status for p in report.probes} == {
        "qdrant": "down",
        "redis": "down",
        "postgres": "down",
    }


@pytest.mark.parametrize("kind", ["qdrant", "redis", "postgres"])
async def test_a_real_client_waiting_on_a_silent_server_is_stopped_by_the_deadline(
    kind: str, silent_server: str
) -> None:
    # The server accepts the TCP connection and never answers: only the deadline can end this.
    redis_client = aioredis.Redis.from_url(f"redis://{silent_server}/0")  # pyright: ignore[reportUnknownMemberType]
    # No client-side timeout on purpose: the runner's deadline alone must stop the wait.
    async with httpx.AsyncClient(timeout=None) as http:  # noqa: S113
        probe: Probe = {
            "qdrant": QdrantProbe(http, f"http://{silent_server}"),
            "redis": RedisProbe(redis_client),
            "postgres": PostgresProbe(f"postgresql://u:p@{silent_server}/db"),
        }[kind]
        started = time.perf_counter()
        report = await run_probes([probe], timeout_s=0.3)
        elapsed = time.perf_counter() - started
    await redis_client.aclose()

    assert report.probes[0].status == "timeout"
    assert elapsed < 2.0
