---
name: wrapup
description: End a konsultant-ai work session — record what went wrong in docs/lessons.md, promote repeated lessons to a test, hook or CLAUDE.md rule, update docs/status.md, and leave the tree committed. Use when the user says "wrap up", "end of session", "done for today", or before switching to another task.
allowed-tools: Read, Glob, Grep, Edit, Write, Bash
---

# Wrap-up

1. `git status`: nothing uncommitted that belongs to the finished work. Unfinished work is listed for
   the user, not committed as is.
2. For each thing that went wrong this session (a red gate, a wrong assumption, a guard that blocked
   or failed to block, a test that did not catch a bug), add a row to `docs/lessons.md`: what
   happened, its cost, what now prevents it.
3. If the same lesson already has a row: turn it into a mechanism now (a test, a guard in
   `tools/hooks/bash_guard.py` or `tools/git_hooks/`, a lint rule) or, failing that, a rule in
   `CLAUDE.md`. Fill the "Became" column.
4. `docs/status.md`: rows of criteria that passed; open items that appeared, each with the milestone that takes it (and `docs/spec.md`
   names it there) or **Limit:**. Work that belongs to the finished milestone is done now, not listed. A decision made after the audit
   (`git log` since its report) is carried into every document that says otherwise (`rg` for the old name).
5. `make ci`, then commit the docs with explicit paths, one commit at a time: read each result
   before the next (a refused hook must stop the sequence; `docs/lessons.md`).

## Stop

A lesson's fix would weaken a gate or a guard: do not apply it; describe it to the user.
