"""Liveness and readiness.

Liveness answers "is this process able to serve?" and touches no dependency: if it did, a Redis
outage would make an orchestrator restart every healthy API process. Readiness answers "can it
serve a real request now?" and checks every dependency.
"""

from collections.abc import Sequence
from typing import Annotated, cast

from fastapi import APIRouter, Depends, Request, Response, status

from konsultant_ai.health.probes import Probe
from konsultant_ai.health.runner import HealthReport, run_probes


def get_probes(request: Request) -> Sequence[Probe]:
    """The probes the lifespan put on `app.state`; none before it has run. Tests override this."""
    # Starlette types `Request.app` and `State` attributes as Any; the lifespan sets a list[Probe].
    state = request.app.state  # pyright: ignore[reportAny]
    return cast(Sequence[Probe], getattr(state, "probes", ()))  # pyright: ignore[reportAny]


def build_health_router(timeout_s: float) -> APIRouter:
    router = APIRouter(prefix="/health", tags=["health"])

    @router.get("/live")
    async def live(response: Response) -> dict[str, str]:
        response.headers["Cache-Control"] = "no-store"
        return {"status": "ok"}

    @router.get("/ready", responses={503: {"model": HealthReport}})
    async def ready(
        response: Response, probes: Annotated[Sequence[Probe], Depends(get_probes)]
    ) -> HealthReport:
        # No probes yet (the lifespan has not started) means not ready, not a server error.
        if probes:
            report = await run_probes(probes, timeout_s)
        else:
            report = HealthReport(status="degraded", probes=[])
        response.headers["Cache-Control"] = "no-store"
        if report.status != "ok":
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return report

    return router
