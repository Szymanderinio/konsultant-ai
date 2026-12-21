# 0005 Guardrails for AI coding agents

## Status

Proposed (2026-12-21).

## Context

AI coding agents write most of this code. Instructions in `CLAUDE.md` are followed most of the time,
which is not enough for the few actions that are expensive to undo: a secret in git history, a force
push, a commit that skipped the hooks, paid GPU time started by mistake.

## Decision

Rules that must always hold are enforced by mechanisms, each tested in `tests/repo_tools/`:

- Claude Code `permissions.deny` for the plain forms, and a `PreToolUse` Bash hook
  (`tools/hooks/bash_guard.py`) for the disguised ones (`git -C x add -A`, `bash -c "cat .env"`).
  It refuses with exit code 2 and a reason the agent can act on, asks the user before
  `runpodctl create|start`, and lets any input it cannot parse through: a guard bug must not block work.
- Git hooks (`.githooks/`, installed by `make install`): `pre-commit` refuses `.env` files, raw data,
  files over 1 MB and key-shaped added lines (Anthropic, Langfuse, Hugging Face, AWS, private keys);
  `commit-msg` enforces English conventional subjects and refuses AI attribution lines.
- An audit clock: `make ci` fails after 20 commits without a dated report in `docs/audits/`.
- A docs check: relative links resolve, `CLAUDE.md` stays under 100 lines (it loads into every
  session), every decision record has its sections and an index entry.

## Alternatives

- Instructions only: no guarantee, and no test that they work.
- A hosted secret scanner: reports after the push, when the key is already public.

## Consequences

Every guard has an "allowed" test list next to the "refused" one: a guard that blocks normal work
gets switched off. The bash hook parses shell with `shlex`, so exotic syntax may slip through; the
git hooks are the second line for what matters most (secrets, attribution).
