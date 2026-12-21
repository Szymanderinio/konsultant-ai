"""The readiness runner: every probe runs concurrently, each under its own deadline.

The fakes below replace network clients so each guarantee is checked on its own: a slow
dependency cannot stall the report, a failing one cannot cancel the others, an error text never
leaves the process, and a cancelled request leaves no probe running in the background.
"""

import asyncio
import time
from typing import final

import pytest

from konsultant_ai.health.runner import run_probes


@final
class OkProbe:
    def __init__(self, name: str) -> None:
        self.name: str = name
        self.calls: int = 0

    async def check(self) -> None:
        self.calls += 1


@final
class FailingProbe:
    def __init__(self, name: str, error: Exception) -> None:
        self.name: str = name
        self.error: Exception = error

    async def check(self) -> None:
        raise self.error


@final
class HangingProbe:
    """Waits far longer than any deadline and records whether it was cancelled."""

    def __init__(self, name: str) -> None:
        self.name: str = name
        self.started: asyncio.Event = asyncio.Event()
        self.cancelled: bool = False

    async def check(self) -> None:
        self.started.set()
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            self.cancelled = True
            raise


async def test_all_probes_ok_gives_ok_report_in_probe_order() -> None:
    probes = [OkProbe("qdrant"), OkProbe("redis"), OkProbe("postgres")]

    report = await run_probes(probes, timeout_s=1.0)

    assert report.status == "ok"
    assert [r.name for r in report.probes] == ["qdrant", "redis", "postgres"]
    assert all(r.status == "ok" and r.error is None for r in report.probes)
    assert all(p.calls == 1 for p in probes)


async def test_failing_probe_degrades_report_without_cancelling_the_others() -> None:
    ok = OkProbe("redis")
    report = await run_probes([FailingProbe("qdrant", ConnectionError("refused")), ok], 1.0)

    assert report.status == "degraded"
    by_name = {r.name: r for r in report.probes}
    assert by_name["qdrant"].status == "down"
    assert by_name["qdrant"].error == "ConnectionError"
    assert by_name["redis"].status == "ok"
    assert ok.calls == 1


async def test_error_text_is_not_exposed_only_the_exception_type() -> None:
    # Driver errors often carry the DSN (user, host, sometimes the password).
    leak = OSError("connection to postgresql://app:s3cret@db:5432 failed")

    report = await run_probes([FailingProbe("postgres", leak)], 1.0)

    assert report.probes[0].error == "OSError"
    assert "s3cret" not in report.model_dump_json()


async def test_hanging_probe_times_out_within_the_deadline_and_is_cancelled() -> None:
    hanging = HangingProbe("qdrant")

    started = time.perf_counter()
    report = await run_probes([hanging, OkProbe("redis")], timeout_s=0.1)
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0, "the report must not wait for the hanging dependency"
    assert report.status == "degraded"
    assert report.probes[0].status == "timeout"
    assert report.probes[0].error is None
    assert report.probes[1].status == "ok"
    assert hanging.cancelled


async def test_probes_run_concurrently_not_one_after_another() -> None:
    probes = [HangingProbe(f"p{i}") for i in range(5)]

    started = time.perf_counter()
    _ = await run_probes(probes, timeout_s=0.2)
    elapsed = time.perf_counter() - started

    # Sequential would take 5 x 0.2 s = 1 s.
    assert elapsed < 0.6


async def test_cancelling_the_request_cancels_every_running_probe() -> None:
    # A client that disconnects cancels the request task; no probe may keep running after it.
    probes = [HangingProbe("qdrant"), HangingProbe("redis")]
    request = asyncio.create_task(run_probes(probes, timeout_s=30.0))
    _ = await asyncio.gather(*(p.started.wait() for p in probes))

    _ = request.cancel()
    with pytest.raises(asyncio.CancelledError):
        await request

    assert all(p.cancelled for p in probes)


async def test_latency_is_measured_per_probe() -> None:
    report = await run_probes([HangingProbe("slow"), OkProbe("fast")], timeout_s=0.1)

    slow, fast = report.probes
    assert slow.latency_ms >= 100
    assert fast.latency_ms < 100


async def test_no_probes_is_a_configuration_error() -> None:
    with pytest.raises(ValueError, match="at least one probe"):
        _ = await run_probes([], timeout_s=1.0)


async def test_the_reason_goes_to_the_server_log_with_credentials_masked(
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = OSError("connect to postgresql://konsultant:s3cret@db:5432/k failed, password=hunter2")

    with caplog.at_level("WARNING", logger="konsultant_ai.health.runner"):
        report = await run_probes([FailingProbe("postgres", error)], timeout_s=1.0)

    assert report.probes[0].error == "OSError"
    assert caplog.messages == [
        "probe postgres is down: OSError: connect to postgresql://konsultant:***@db:5432/k failed,"
        + " password=***"
    ]


async def test_a_timeout_is_logged_with_its_deadline(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level("WARNING", logger="konsultant_ai.health.runner"):
        _ = await run_probes([HangingProbe("qdrant")], timeout_s=0.05)

    assert caplog.messages == ["probe qdrant timed out after 0.05 s"]
