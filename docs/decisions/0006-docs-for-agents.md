# 0006 Documentation an agent can use

## Status

Accepted (2026-12-21, reviewed with the owner).

## Context

An agent starts every session with no memory. It reads `CLAUDE.md` (Claude Code) or `AGENTS.md`
(other agents) first, then whatever those point at. A long root file costs context in every session;
a missing one makes the agent rediscover the project each time, and guess.

## Decision

- `CLAUDE.md` is a map: what the project is, eleven rules, the layout, commands, skills and traps, at
  most 100 lines (checked). `AGENTS.md` is a symlink to it.
- Each fact has one home: product and acceptance criteria in `docs/spec.md`, progress in
  `docs/status.md`, code layout in `docs/architecture.md`, reasons in `docs/decisions/`, test policy in
  `docs/testing.md`, mistakes in `docs/lessons.md`.
- The README is for a person who sees the project for the first time: at most 1200 words (checked), with the results that
  matter. The tables behind them are in `docs/measurements.md` (accepted 2026-12-30). Ten READMEs of known projects, among
  them LangGraph, Qdrant, RAGAS, LiteLLM and Langfuse, had 338 to 5038 words that day (`wc -w`), median 1170; ours had 5581.
- Module docstrings say what the module owns and what it does not.
- Procedures are skills in `.claude/skills/` (`milestone`, `audit`, `wrapup`), loaded only when used.
- Self-improvement: a mistake becomes a row in `docs/lessons.md`; the second time, a test, a hook or a
  rule. The `wrapup` skill runs this at the end of a session; the `audit` skill checks it was done.
- Everything in the repository is in English.

## Alternatives

- One long README for people and agents: either too long for people or too thin for agents.
- Generated reference pages: worth it once there are routes and tables to list (from M4).

## Consequences

Adding a fact means finding its one home; the docs check catches dead links when files move.
