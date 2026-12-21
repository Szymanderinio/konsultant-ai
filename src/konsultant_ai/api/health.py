"""Liveness and readiness.

Liveness answers "is this process able to serve?" and touches no dependency: if it did, a Redis
outage would make an orchestrator restart every healthy API process. Readiness answers "can it
serve a real request now?" and checks every dependency.
"""

from collections.abc import Callable, Sequence

from fastapi import APIRouter, Response, status

from konsultant_ai.health.probes import Probe
from konsultant_ai.health.runner import HealthReport, run_probes


def build_health_router(probes: Callable[[], Sequence[Probe]], timeout_s: float) -> APIRouter:
    """`probes` is called per request: the real ones exist only once the lifespan has started."""
    router = APIRouter(prefix="/health", tags=["health"])

    @router.get("/live")
    async def live(response: Response) -> dict[str, str]:
        response.headers["Cache-Control"] = "no-store"
        return {"status": "ok"}

    @router.get("/ready", responses={503: {"model": HealthReport}})
    async def ready(response: Response) -> HealthReport:
        current = probes()
        # No probes yet (the lifespan has not started) means not ready, not a server error.
        if current:
            report = await run_probes(current, timeout_s)
        else:
            report = HealthReport(status="degraded", probes=[])
        response.headers["Cache-Control"] = "no-store"
        if report.status != "ok":
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return report

    return router
