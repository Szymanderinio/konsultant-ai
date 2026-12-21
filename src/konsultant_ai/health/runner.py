"""Run every probe concurrently, each under its own deadline, and build one report.

The runner never raises because a dependency failed: a failure is a result. It only propagates
cancellation (the client went away), which the TaskGroup turns into cancelling every probe.
"""

import asyncio
import time
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel

from konsultant_ai.health.probes import Probe

ProbeStatus = Literal["ok", "down", "timeout"]


class ProbeResult(BaseModel):
    name: str
    status: ProbeStatus
    latency_ms: float
    # The exception type only: driver messages can carry a DSN with a password.
    error: str | None = None


class HealthReport(BaseModel):
    status: Literal["ok", "degraded"]
    probes: list[ProbeResult]


async def run_probes(probes: Sequence[Probe], timeout_s: float) -> HealthReport:
    if not probes:
        raise ValueError("readiness needs at least one probe")
    # A cancelled request cancels every probe (gather would do that too). TaskGroup adds the
    # case gather leaves open: if a probe raises past _run_one (a bug), the others are cancelled
    # and the error surfaces instead of a sibling running on in the background.
    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(_run_one(probe, timeout_s)) for probe in probes]
    results = [task.result() for task in tasks]
    status = "ok" if all(r.status == "ok" for r in results) else "degraded"
    return HealthReport(status=status, probes=results)


async def _run_one(probe: Probe, timeout_s: float) -> ProbeResult:
    started = time.perf_counter()
    status: ProbeStatus = "ok"
    error: str | None = None
    try:
        async with asyncio.timeout(timeout_s):
            await probe.check()
    except TimeoutError:
        status = "timeout"
    except Exception as exc:  # any failure of a dependency is a result, not a crash
        status, error = "down", type(exc).__name__
    latency_ms = round((time.perf_counter() - started) * 1000, 1)
    return ProbeResult(name=probe.name, status=status, latency_ms=latency_ms, error=error)
