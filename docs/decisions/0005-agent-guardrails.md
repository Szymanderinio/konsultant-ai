# 0005 Guardrails for AI coding agents

## Status

Accepted (2026-12-21, reviewed with the owner).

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
  interpreter, backslash line breaks, and git's long-option prefixes (`--no-verif`). It refuses with exit code 2 and a reason
  the agent can act on; it asks the user before `runpodctl pod create|start`,
  `runpodctl serverless create` and their legacy forms (`create pod`, `start pod`; all listed in the
  [runpodctl docs](https://github.com/runpod/runpodctl/tree/main/docs), read 2026-12-21), before
  anything that puts code on GitHub (`git push`, `git subtree push`, `gh pr create|merge`, `gh repo|release create`, and a merge, a
  pull request, a file or a branch written through `gh api`; the owner's rule of 2026-12-30) and before git commands that throw away work: `reset --hard`, `clean -f`, `branch -D` (or `-d` with
  `--force`), `stash drop|clear`, `restore` of the working tree, `checkout -- | . | -f`,
  `switch -f|--discard-changes`. Input it cannot parse passes: a guard bug must not block work.
  Since 2027-01-01 it also refuses to let Python import from a folder (`PYTHONPATH`, the folder of the script, or the folder of the shell for `-c`, `-m` and a heredoc) where a file has the name of a module of
  Python, such as `code.py`: pytest asked for that module and ran an old script that edits this repository. Ruff has the same rule for a project
  ([A005](https://docs.astral.sh/ruff/rules/stdlib-module-shadowing/)), and it does not see the folders of a command.
- `permissions.ask` repeats the push rules: an ask rule [stops for the user in every mode](https://code.claude.com/docs/en/permission-modes.md#actions-no-mode-auto-approves),
  also when prompts are bypassed (read 2026-12-30).
- `permissions.deny` also covers the Read tool: `Read(.env)` and `Read(.env.*)` match at any depth,
  and `Read(!.env.example)` after them carves the example out (Claude Code permissions docs, read
  2026-12-21: a `!` negation applies to the rules listed before it).
- Git hooks (`.githooks/`, installed by `make install`): `pre-commit` refuses `.env` files, raw data,
  files over 1 MB, key-shaped added lines (Anthropic, Langfuse, Hugging Face, AWS, private keys), Python that ruff
  refuses, since 2026-12-30 red unit tests, and red tests of the tools when the commit touches them or the documents whose numbers they compare, and
  since 2027-01-01 wrong types anywhere in the repository, warnings too: `make lint` had been red for 19 commits and nobody saw it;
  `commit-msg` enforces English conventional subjects and refuses AI attribution lines.
- An audit clock: `make ci` fails after 20 commits without a new dated report in `docs/audits/`
  (editing an old report does not reset it; a staged new report lets its own commit pass).
- A docs check: relative links resolve, `CLAUDE.md` stays within 100 lines (it loads into every
  session), every decision record has the template's five sections and an index entry, and the
  test counts in `docs/testing.md` match what pytest collects. A milestone marked done links its audit, and the
  Status block of the README names it (2026-12-26): a squash merge makes a milestone one commit on
  `main`, so the audit clock alone would rarely fire.

## Alternatives

- Instructions only: no guarantee, and no test that they work.
- A hosted secret scanner: reports after the push, when the key is already public.

## Consequences

Every guard has an "allowed" test list next to the "refused" one: a guard that blocks normal work
gets switched off (a heredoc commit message that mentions `git add -A` passes; a `grep` pattern
`.env` is not a file name).

Claude Code loads the hook, the deny rules and `CLAUDE.md` from the folder a session starts in. A
session started elsewhere has only the git hooks, unless that folder's settings run the same guard
(found on 2026-12-26: the sessions that built M2 started in another folder).

The bash hook stops mistakes, not an adversary. Known misses, by design:

- a path built at run time: `cat "$(printf .en)v"` (while `F=.env; cat "$F"` is refused);
- code read from a file: `python3 script.py` where the script opens `.env`;
- `echo .env | xargs cat`, brace expansion (`cat {.env,}`), a crafted `GIT_CONFIG_GLOBAL` file;
- a library that loads `.env` itself: `python -c 'from dotenv import dotenv_values; ...'`;
- a command started by a program that the guard does not know as a wrapper: `find -exec git push`, `setsid git push`;
- a script that another command writes: `printf 'git push\n' | sh`, `bash -c "$(cat <<EOF ...)"`;
- another way to GitHub than `git push` and `gh`: `git send-pack`, `curl` to its API;
- a merge or a revert without a conflict: git runs no `pre-commit` hook for it, so `make ci` is what stops red tests;
- input with unbalanced quotes (`cat ".env`), passed rather than guessed;
- a script whose folder the line does not say: a name from a loop (`for f in ...; do python3 $f`), a `cd` before `bash -c`, or `uv run` with `--directory`, with another option that has a value, or with a variable;
- a script with the name of an installed package (`build.py`), and every name when the first `python3` is older than 3.10: it has no list of its modules.

False alarms it keeps on purpose: a `cd` inside brackets, which the guard takes for the rest of the line too; a heredoc fed to `python3 -` that mentions `.env` (the guard cannot
tell code from a string; try the guard through pytest), `git -c core.hooksPath=...` with any value,
`git config core.hooksPath ./.githooks` (only the exact value `.githooks` is allowed),
and any `.env.*` name but `.env.example`, which matches `.gitignore`.

`test_known_misses_listed_in_decision_0005` pins this list, so it stays true when the guard changes.

The git hooks are the second line for what matters most (secrets, attribution), and the key's
spending limit is the last. Three independent reviews on 2026-12-21 found 15, 14 and 10 issues;
each bypass and false alarm they proved is now a test case.
