"""Dependency health: probes for Qdrant, Redis and Postgres and the runner that checks them.

Owns: what "ready" means and the deadline per check. Does NOT own: HTTP status codes (`api`).
"""
