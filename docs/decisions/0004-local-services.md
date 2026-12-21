# 0004 Local services in one compose file

## Status

Accepted (2026-12-21, reviewed with the owner).

## Context

Development runs on a MacBook with 18 GB of RAM that also runs embedding models (M2) and other
projects' databases. Checked on 2026-12-21 with `lsof -nP -iTCP:<port> -sTCP:LISTEN` and `docker ps`:
5432 and 55432 were taken by other projects' Postgres containers; 6379 and 6333 were free, and the
non-default ports for Redis and Qdrant keep the three services consistent and clear of future
collisions.

## Decision

`compose.yaml` runs Qdrant, Redis and Postgres for development and the integration tests:

- tags pinned to a patch version: `qdrant/qdrant:v1.20.2`, `redis:8.12.2`, `postgres:18.7` (pulled and run on 2026-12-21; the floating `redis:8.12` and `postgres:18` had the same image ids);
- ports bound to `127.0.0.1` only, on non-default host ports: Qdrant 56333, Redis 56379,
  Postgres 55433;
- memory limits: Qdrant 1 GB, Postgres 512 MB, Redis 256 MB (idle use measured with `docker stats`:
  30 MB, 35 MB, 6 MB);
- a healthcheck on each, so `docker compose up --wait` returns only when all three are usable. The Qdrant
  image has bash but no curl or wget (checked), so its check sends `GET /readyz` over bash `/dev/tcp`.
- Postgres 18 keeps its data in `/var/lib/postgresql/18/docker` (`$PGDATA` in the image), so the volume
  mounts the parent `/var/lib/postgresql`.

## Alternatives

- Qdrant in local mode (in-process): no server to run, but not the deployment shape, and its async
  client behaviour is what M4 needs to test.
- Default ports: collide with other projects on this machine.

## Consequences

`make up` is the one way to get the services; the same file serves the CI integration job.
The Qdrant healthcheck depends on bash staying in the image: a failing healthcheck after an image
bump is the signal.
