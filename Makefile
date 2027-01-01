.PHONY: help install up down dev format lint test test-integration test-corpus docs-check github-links audit-due readme-media corpus lemma-model index tables compare compare-search compare-answers compare-agent compare-guards compare-harm compare-sorting compare-masking hand-offs judge gate ci ci-fresh

help:  ## list the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-18s %s\n", $$1, $$2}'

install:  ## Python env, dev tools and the git hooks
	uv sync
	git config core.hooksPath .githooks

up:  ## start Qdrant, Redis, Postgres and wait until healthy
	docker compose up -d --wait

down:  ## stop the services (data volumes stay)
	docker compose down

dev: up lemma-model  ## the API on :8000 (needs `make index` once)
	uv run --group embeddings --group lemmas uvicorn konsultant_ai.api.app:create_app --factory --reload --reload-dir src --port 8000

format:  ## apply ruff formatting and safe fixes
	uv run ruff format .
	uv run ruff check --fix .

lint:  ## ruff, formatting, types, layer contracts
	uv run ruff check .
	uv run ruff format --check .
	uv run basedpyright
	uv run lint-imports

test:  ## unit and tool tests: no services needed
	uv run pytest

test-integration: up  ## tests against the compose services
	uv run pytest -m integration

test-corpus: lemma-model  ## tests on the real documents and Polish model (needs `make corpus`)
	uv run --group lemmas pytest -m corpus

docs-check:  ## links, CLAUDE.md and README budgets, decision records
	uv run python tools/docs_check.py

audit-due:  ## fails when the periodic audit is overdue
	uv run python tools/audit_due.py

corpus:  ## download the sources (hash-checked) and convert them with Docling
	uv run --group corpus python -m konsultant_ai.corpus

lemma-model:  ## download the Polish spaCy model (GPL-3.0, hash-checked) to data/models/
	uv run python -m konsultant_ai.retrieval.lemmas

index: up lemma-model  ## read the terms for planted orders (0.07 USD, only with a Claude key), then build the index the service searches (needs `make corpus`)
	uv run --group embeddings python -m konsultant_ai.answering.guard
	uv run --group embeddings --group lemmas python -m konsultant_ai.retrieval.terms

tables: up  ## create the tables of the agent and load the invented policies
	uv run python -m konsultant_ai.agent.store

compare:  ## compare embedding models and chunkers (needs `make corpus`), write the table in docs/measurements.md
	uv run --group embeddings python -m konsultant_ai.evaluation.compare

compare-search: up lemma-model  ## compare searches and rerankers (needs `make corpus`), write the table in docs/measurements.md
	uv run --group embeddings --group lemmas python -m konsultant_ai.evaluation.compare_search $(if $(FIRST),--first $(FIRST)) $(if $(SHORT),--short)

compare-answers: up lemma-model  ## compare the answering models (needs `make index`, a Claude key and Ollama; costs about 2 USD), write the table in docs/measurements.md
	uv run --group embeddings --group lemmas python -m konsultant_ai.evaluation.compare_answers $(if $(FIRST),--first $(FIRST)) $(if $(BATCH),--batch)

compare-agent: up lemma-model  ## let the agent talk through the scripted conversations (needs `make index` and a Claude key; costs about 1.25 USD), write the table in docs/measurements.md
	uv run --group embeddings --group lemmas python -m konsultant_ai.evaluation.compare_agent $(if $(TUNING),--tuning) $(if $(RUNS),--runs $(RUNS)) $(if $(HAIKU),--haiku)

hand-offs: up lemma-model  ## what a consultant gets, on 10 conversations 4 times each (needs `make index` and a Claude key; costs about 1 USD), write the table in docs/measurements.md
	uv run --group embeddings --group lemmas python -m konsultant_ai.evaluation.hand_offs

compare-guards:  ## compare the filters for attacks (needs `make corpus`, a Claude key and access to Llama Prompt Guard 2 on Hugging Face; costs about 0.15 USD), write the tables in docs/measurements.md; FREE=1: without Claude, only prints
	uv run --group embeddings python -m konsultant_ai.evaluation.compare_guards $(if $(FREE),--free)

compare-harm:  ## compare the filters for a crisis and a threat (needs a Claude and an OpenAI key; costs about 0.50 USD), write the table in docs/measurements.md; SECOND=1: only the second question, on new messages
	uv run --group embeddings python -m konsultant_ai.evaluation.compare_harm $(if $(SECOND),--second)

compare-sorting:  ## compare the models that sort messages by what the customer wants (needs a Claude key, about 0.10 USD; Ollama and the server of basal, one at a time), write the table in docs/measurements.md; ONLY=basal, bielik, haiku or regression: one model, no table
	uv run --group embeddings python -m konsultant_ai.evaluation.compare_sorting $(if $(ONLY),--only $(ONLY))

compare-masking:  ## count the personal data that the masking lets through (free), write the table in docs/measurements.md; SHOW=1: only prints, with every mistake
	uv run python -m konsultant_ai.evaluation.compare_masking $(if $(SHOW),--show)

judge:  ## mark answers with the candidates for the judge (needs Ollama with `qwen3.5:9b-q4_K_M` and `gemma4:12b-it-q4_K_M`; free), only prints; EXAM=1: the chosen one on the 30 answers of the exam, once
	uv run python -m konsultant_ai.evaluation.judge $(if $(filter 1,$(EXAM)),--exam)

gate:  ## refuse a prompt or a model that answers 20 questions worse (needs `make corpus` and a Claude key; costs about 0.25 USD)
	uv run $(if $(DRAW),--group embeddings --group lemmas) python -m konsultant_ai.evaluation.gate $(if $(DRAW),--draw)

readme-media: up lemma-model  ## recapture the images of CONTRIBUTING.md from the running system
	uv run --group embeddings --group lemmas python tools/readme_media.py

github-links:  ## after a merge: every link of the README and CONTRIBUTING.md, as GitHub shows them
	uv run python tools/github_links.py

ci: lint docs-check audit-due test  ## what every commit must pass

ci-fresh:  ## before a push: `make ci` as GitHub runs it, in a new clone of the last commit
	@# Port 9 has nothing behind it: the services and the models of this laptop are out of reach.
	@d=$$(mktemp -d) && export HF_HOME="$$d/models" QDRANT_URL=http://127.0.0.1:9 \
		REDIS_URL=redis://127.0.0.1:9 POSTGRES_DSN=postgresql://127.0.0.1:9/none && (git clone -q . "$$d/repo" && cd "$$d/repo" && uv sync --locked -q && $(MAKE) ci); \
	code=$$?; rm -rf "$${d:?}"; exit $$code
