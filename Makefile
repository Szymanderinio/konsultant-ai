.PHONY: install up down dev lint format test test-integration ci

install:  ## Python env and dev tools
	uv sync

up:  ## start Qdrant, Redis, Postgres and wait until healthy
	docker compose up -d --wait

down:  ## stop the services (data volumes stay)
	docker compose down

dev:  ## the API on :8000
	uv run uvicorn konsultant_ai.api.app:create_app --factory --reload --port 8000

format:
	uv run ruff format .
	uv run ruff check --fix .

lint:  ## ruff, formatting, types, layer contracts
	uv run ruff check .
	uv run ruff format --check .
	uv run basedpyright
	uv run lint-imports

test:  ## unit tests: no services needed
	uv run pytest

test-integration: up  ## tests against the compose services
	uv run pytest -m integration

ci: lint test  ## what every change must pass before a commit
