# Contributing

The same workflow for people and AI coding agents. The rules an agent loads every session are in
[`CLAUDE.md`](CLAUDE.md).

## Setup

```sh
make install   # uv sync and the git hooks (core.hooksPath = .githooks)
make up        # Qdrant, Redis, Postgres from compose.yaml
make tables    # the tables of the agent and its invented policies
make ci        # must pass before every commit
```

Copy `.env.example` to `.env` for the API keys. `.env` never leaves your machine.

## Try it

`make dev` starts the API on :8000; the README has the first question. A conversation starts with an insurer and gets an
id; each message is answered over SSE, and `{"confirm": true}` is the button under the data of a claim:

```sh
curl localhost:8000/conversations -H 'content-type: application/json' -d '{"insurer": "PZU"}'
curl -N localhost:8000/conversations/<id>/messages -H 'content-type: application/json' \
  -d '{"text": "Zgłoś szkodę: wczoraj ktoś porysował mi drzwi. Polisa PL-318542."}'
```

`make compare-answers` also asks a local model, in [Ollama](https://ollama.com):
`ollama pull SpeakLeash/bielik-minitron-7B-v3.0-instruct:Q4_K_M` (4.5 GB).

![Readiness: HTTP 200 with every service up, 503 naming Redis after it is stopped](docs/readme/health.svg)

## Measure

The `compare` commands and `make hand-offs` write their tables to [`measurements.md`](docs/measurements.md), the others only print:

```sh
make compare            # score 3 models x 3 chunkers; the first run downloads several GB of models
make compare-search     # score 4 searches, each without a reranker and with two (25 minutes on an M3 Pro)
make compare-answers    # the answering models on 137 questions; about 2 USD
make compare-answers BATCH=1  # only the chosen model, through the Batch API, without the seconds; about 0.85 USD
make gate               # after a change of the answering prompt or model: 20 questions, about 0.25 USD, only printed
make judge              # the candidates for the judge on labelled answers, 4 hours on a laptop, free; EXAM=1: the chosen one on the exam
make compare-agent      # the agent on 20 scripted conversations, 4 times each; about 1.25 USD
make hand-offs          # what a consultant gets, on 10 other conversations, 4 times each; about 1 USD
make compare-guards     # the filters for attacks on 226 texts and 1000 of MASSIVE; 5 GB of models, about 0.15 USD
make compare-harm       # the filters for a crisis and a threat on 410 messages and 1000 of MASSIVE; about 0.50 USD
make compare-sorting    # four models that tell what a customer wants, on 300 messages; about 0.10 USD
make compare-masking    # what the masking lets through on 1100 messages; free, a few seconds
make test-corpus        # quotes, chunks, tables and word forms on the real documents; downloads the
                        # Polish spaCy model, 27 MB, GPL-3.0 (see the README)
```

Two filters need their terms accepted on Hugging Face and `hf auth login`: Llama Prompt Guard 2 (`make compare-guards`) and Bielik Guard
(`make compare-harm`). `make compare-sorting` asks two local models, one at a time: Bielik in Ollama, and basal through its own server, on Apple
Silicon: `pip install "basal-engine[mlx]==3.0.7"` in an environment of its own, then the command above `BASAL` in
`src/konsultant_ai/evaluation/compare_sorting.py`. `ONLY=haiku` or `ONLY=regression` runs without them.

## A unit of work

1. Pick the milestone in [`spec.md`](docs/spec.md); write or sharpen its acceptance criteria first.
2. Record any choice someone could make differently in [`decisions/`](docs/decisions/README.md).
3. Write the test that fails, then the code, then the missing cases ([`testing.md`](docs/testing.md)).
4. `make ci` green; commit with explicit paths.
5. At the end of a milestone: the `audit` skill, then `wrapup`; after a change of the answering prompt or model also the
   label `gate` on the pull request.
6. A milestone goes to `main` through a pull request: first `make ci-fresh`, then `git push -u origin <branch>`,
   `gh pr create`, CI green, `gh pr merge --squash --delete-branch`. The owner confirms each of the three:
   the guard stops an agent there, and the agent first says what goes out and which checks passed. CI runs on pull
   requests and on pushes to `main`; pushing a branch alone runs nothing. After the merge `make github-links` follows every
   link of the README and of this page on GitHub.
7. Update [`status.md`](docs/status.md) when a milestone criterion passes; add a lesson when something
   went wrong ([`lessons.md`](docs/lessons.md)).

## Commits

- Subject: `<type>(<scope>): <subject>`, at most 72 characters, English. Types: `feat`, `fix`, `docs`,
  `test`, `refactor`, `perf`, `build`, `ci`, `chore`.
- Body: what changed and why, a few short points.
- No AI attribution lines. The `commit-msg` hook refuses them; the `pre-commit` hook refuses secrets,
  `.env` files, raw data, files over 1 MB, Python that ruff refuses, wrong types, and red unit tests when code,
  tests or data change (12 s), or red tests of the tools when those, the settings or the numbers of the README change (45 s).

## Guardrails

| Layer | Where | What it stops |
|---|---|---|
| Claude Code deny rules | `.claude/settings.json` | the plain forms: `git add -A`, `push -f`, reading `.env`; asks before a push |
| Bash hook | `tools/hooks/bash_guard.py` | the disguised forms (`git -C x add -A`, `bash -c "cat .env"`) and a script that would take the place of a module of Python; asks before a push, a pull request and a merge, before paid GPU time and before git commands that throw work away |
| Git hooks | `.githooks/`, `tools/git_hooks/` | secrets, big files, Python that ruff refuses, red tests; bad commit messages |
| Lint | `pyproject.toml` | blocking calls in async code (ruff `ASYNC`), layer breaks (import-linter), type holes (basedpyright, warnings fail) |
| Audit clock | `tools/audit_due.py` | more than 20 commits without a quality audit |
| Docs check | `tools/docs_check.py` | dead links, this page outside the main folder, an oversized `CLAUDE.md` or README, a README number that `measurements.md` does not have, incomplete decision records, test counts that differ from pytest, a done milestone without an audit, an open item that no coming milestone takes, a README status behind `status.md` |

Each guardrail except lint has tests in `tests/repo_tools/`, including what it must let through.
`timeout 60 git push --force origin main`, for example, ends with exit 2 and "rewrites or deletes pushed history; push a
new commit instead".

![The Bash hook refusing a force push, a .env read and git add -A, and allowing a normal commit](docs/readme/guard.svg)

Both images on this page are captured from the running system by [`tools/readme_media.py`](tools/readme_media.py)
(`make readme-media`, after `make up`); nothing in them is drawn by hand.

Two settings in `.claude/settings.json` are not guardrails: `attribution` set to empty strings
stops Claude Code from adding its own co-author line to commits and pull requests, and
`env.KIT_STACK` selects the owner's Claude Code plugin rules for Python and Docker (without that
plugin it does nothing).
