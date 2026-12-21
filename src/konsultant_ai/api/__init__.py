"""HTTP transport: the FastAPI app, its lifespan and routes.

Owns: request/response shapes and status codes. Does NOT own: what a dependency check means
(`konsultant_ai.health`) or where settings come from (`konsultant_ai.config`).
"""
