# 0003 Liveness and readiness, concurrent probes with a deadline each

## Status

Accepted (2026-12-21, reviewed with the owner).

## Context

The service depends on Qdrant, Redis and Postgres. An orchestrator (Docker, Kubernetes) restarts a
container whose liveness check fails and stops routing traffic to one whose readiness check fails.
A health endpoint that waits on a hung dependency becomes the outage it should report.

## Decision

- `GET /health/live` touches no dependency: a Redis outage must not restart healthy API processes.
- `GET /health/ready` runs one probe per dependency, concurrently in an `asyncio.TaskGroup`, each under
  its own `asyncio.timeout` (default 2 s, `PROBE_TIMEOUT_S`). It answers 200 when all are ok and 503
  otherwise, with each probe's status (`ok`, `down`, `timeout`) and latency.
- A failure is a result, not an exception; only the exception type leaves the process (driver
  messages can carry the DSN with its password).
- Both responses are `Cache-Control: no-store`.
- The Postgres probe opens a new connection per check: readiness then also proves that new connections
  work (auth, `max_connections`), which a pooled connection would hide. Revisit when the app gets a
  pool (M5): then the probe checks the pool.

## Alternatives

- `asyncio.gather`: cancels the probes when the request is cancelled, like `TaskGroup`, but if a probe
  raised past the runner, its siblings would keep running
  ([`experiments/asyncio_cancellation.py`](../../experiments/asyncio_cancellation.py), output in its
  docstring).
- One shared deadline for all probes: one hung dependency would mark the others as timed out too.
- Returning the exception message: useful for debugging, a credential leak in production.

## Consequences

Readiness takes at most about one probe deadline, however many dependencies hang (tested: 5 hanging
probes with a 0.2 s deadline finish under 0.6 s). Integration tests prove each real client yields to
the event loop, so the deadline can stop it; a blocking client would hang the test instead.
