# 0002 Quality gates that block, not report

## Status

Accepted (2026-12-21, reviewed with the owner).

## Context

Most of the code here will be written with AI coding agents. A gate is only useful if it stops a bad
change by itself; a report that someone has to read is skipped under time pressure. The failure this
project fears most is a blocking call inside `async def` (it freezes every request at once; the
owner hit it in an earlier project: 26 of 139 end-to-end tests hung).

## Decision

`make ci` must pass before every commit (locally by instruction: rule 9 of `CLAUDE.md`; the GitHub Actions
workflow runs it on pushes to `main` and on pull requests once the repository is published), and it fails on:

- ruff with `E, W, F, I, UP, B, SIM, RUF`, `ASYNC` (blocking calls in async code), `S` (bandit),
  `PT`, and complexity limits (`C901` 10, branches 12, statements 50);
- `ruff format --check`;
- basedpyright in `recommended` mode with `failOnWarnings = true`; `# type: ignore` is disabled, so a
  deliberate exception is a named `# pyright: ignore[rule]` with its reason; one rule is off,
  `reportUnusedCallResult` (a discarded return value such as `write_text`'s byte count is not a bug);
- import-linter layer contracts;
- pytest with `filterwarnings = error`, `--strict-markers`, `--strict-config`;
- the docs check and the audit clock ([0005](0005-agent-guardrails.md)).

basedpyright and ruff are pinned to one minor version each: a new minor adds checks, so an upgrade is
a deliberate re-baseline, not a surprise in CI.

## Alternatives

- mypy: would work; basedpyright was chosen for its `reportAny` check
  ([docs](https://docs.basedpyright.com/latest/configuration/config-files/#reportany); here it
  flagged `json.load` results and `request.app.state` access, both now typed) and to match the
  owner's other project.
- Coverage thresholds: measure lines run, not bugs caught; `docs/testing.md` asks for a failing-first
  check on each new test instead.
- Mutation testing and complexity dashboards: they report, they do not block.

## Consequences

The first lint pass on new code costs a few minutes of typing work (`@final`, typed fakes, typed JSON
parsing). Untyped third-party APIs get a named ignore with the reason next to it.
