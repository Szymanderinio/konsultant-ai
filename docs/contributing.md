# Contributing

The same workflow for people and AI coding agents. The rules an agent loads every session are in
[`CLAUDE.md`](../CLAUDE.md).

## Setup

```sh
make install   # uv sync and the git hooks (core.hooksPath = .githooks)
make up        # Qdrant, Redis, Postgres from compose.yaml
make tables    # the tables of the agent and its invented policies
make ci        # must pass before every commit
```

Copy `.env.example` to `.env` for the API keys. `.env` never leaves your machine.

## A unit of work

1. Pick the milestone in [`spec.md`](spec.md); write or sharpen its acceptance criteria first.
2. Record any choice someone could make differently in [`decisions/`](decisions/README.md).
3. Write the test that fails, then the code, then the missing cases ([`testing.md`](testing.md)).
4. `make ci` green; commit with explicit paths.
5. A milestone goes to `main` through a pull request: `git push -u origin <branch>`,
   `gh pr create`, CI green, the owner's yes, `gh pr merge --squash --delete-branch`. CI runs on pull
   requests and on pushes to `main`; pushing a branch alone runs nothing.
6. Update [`status.md`](status.md) when a milestone criterion passes; add a lesson when something
   went wrong ([`lessons.md`](lessons.md)).

## Commits

- Subject: `<type>(<scope>): <subject>`, at most 72 characters, English. Types: `feat`, `fix`, `docs`,
  `test`, `refactor`, `perf`, `build`, `ci`, `chore`.
- Body: what changed and why, a few short points.
- No AI attribution lines. The `commit-msg` hook refuses them; the `pre-commit` hook refuses secrets,
  `.env` files, raw data, files over 1 MB and Python that ruff refuses.

## Guardrails

| Layer | Where | What it stops |
|---|---|---|
| Claude Code deny rules | `.claude/settings.json` | the plain forms: `git add -A`, `push -f`, reading `.env` |
| Bash hook | `tools/hooks/bash_guard.py` | the disguised forms (`git -C x add -A`, `bash -c "cat .env"`); asks before paid GPU time and before git commands that throw work away |
| Git hooks | `.githooks/`, `tools/git_hooks/` | secrets, big files and Python that ruff refuses; bad commit messages |
| Lint | `pyproject.toml` | blocking calls in async code (ruff `ASYNC`), layer breaks (import-linter), type holes (basedpyright, warnings fail) |
| Audit clock | `tools/audit_due.py` | more than 20 commits without a quality audit |
| Docs check | `tools/docs_check.py` | dead links, an oversized `CLAUDE.md`, incomplete decision records, README test counts that differ from pytest, a done milestone without an audit, a README status behind `status.md` |

Each guardrail except lint has tests in `tests/repo_tools/`, including what it must let through.

Two settings in `.claude/settings.json` are not guardrails: `attribution` set to empty strings
stops Claude Code from adding its own co-author line to commits and pull requests, and
`env.KIT_STACK` selects the owner's Claude Code plugin rules for Python and Docker (without that
plugin it does nothing).
