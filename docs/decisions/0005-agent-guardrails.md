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
  (`tools/hooks/bash_guard.py`) for the disguised ones. It resolves what a command really runs: a
  path (`/usr/bin/git`), wrappers with options (`env -i`, `timeout 60`, `uv run`), `bash -lc` and
  `eval` bodies, `$(...)` outside single quotes, text piped or redirected into a shell or an
  interpreter, and git's long-option prefixes (`--no-verif`). It refuses with exit code 2 and a reason
  the agent can act on; it asks the user before `runpodctl pod create|start`,
  `runpodctl serverless create` and their legacy forms (`create pod`, `start pod`; all listed in the
  [runpodctl docs](https://github.com/runpod/runpodctl/tree/main/docs), read 2026-12-21) and before
  `git reset --hard`, `clean -f`, `branch -D`, `stash drop|clear`. Input it cannot parse passes: a
  guard bug must not block work.
- Git hooks (`.githooks/`, installed by `make install`): `pre-commit` refuses `.env` files, raw data,
  files over 1 MB and key-shaped added lines (Anthropic, Langfuse, Hugging Face, AWS, private keys);
  `commit-msg` enforces English conventional subjects and refuses AI attribution lines.
- An audit clock: `make ci` fails after 20 commits without a new dated report in `docs/audits/`
  (editing an old report does not reset it).
- A docs check: relative links resolve, `CLAUDE.md` stays within 100 lines (it loads into every
  session), every decision record has the template's five sections and an index entry.

## Alternatives

- Instructions only: no guarantee, and no test that they work.
- A hosted secret scanner: reports after the push, when the key is already public.

## Consequences

Every guard has an "allowed" test list next to the "refused" one: a guard that blocks normal work
gets switched off (a heredoc commit message that mentions `git add -A` passes; a `grep` pattern
`.env` is not a file name).

The bash hook stops mistakes, not an adversary. Known misses, by design:

- a path built at run time: `cat "$(printf .en)v"` (while `F=.env; cat "$F"` is refused);
- code read from a file: `python3 script.py` where the script opens `.env`;
- `echo .env | xargs cat`, brace expansion (`cat {.env,}`), a crafted `GIT_CONFIG_GLOBAL` file;
- input with unbalanced quotes (`cat ".env`), passed rather than guessed.

`test_known_misses_listed_in_decision_0005` pins this list, so it stays true when the guard changes.

The git hooks are the second line for what matters most (secrets, attribution), and the key's
spending limit is the last. An independent review on 2026-12-21 found 15 issues; each bypass it
proved is now a test case.
