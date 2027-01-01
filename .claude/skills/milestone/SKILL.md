---
name: milestone
description: Start or continue a milestone of docs/spec.md in konsultant-ai — acceptance criteria as commands first, decisions recorded, tests before code, status updated when a criterion passes. Use when asked to "start M2", "work on the corpus", "next milestone" or to build any feature of the spec.
allowed-tools: Read, Glob, Grep, Edit, Write, Bash
---

# Milestone

## Steps

1. Read `docs/spec.md` (the milestone), `docs/status.md`, `docs/architecture.md` and the decision
   records it touches. Read `docs/lessons.md`.
2. Work on the milestone's branch (rule 9 of `CLAUDE.md`). `git branch --list 'feat/m<N>-*'` shows it:
   switch to it, or create it with `git fetch` and
   `git switch -c feat/m<N>-<slug> --no-track origin/main`. A leftover `feat/m<N-1>-*` branch means the
   previous milestone is not on `main`: stop and ask.
3. Rewrite each acceptance criterion of the milestone as a command that passes or fails, or a table a
   named script produces. Show them to the user and wait for agreement before any code.
4. List every choice someone could make differently (library, model id, threshold, data source). For
   each: read the source now (docs, package code, a run) and count how often the case it is for comes up,
   write a record from
   `docs/decisions/0000-template.md` with status `Proposed`, add it to the index, and ask the user.
   When a measurement decides, the record says on which questions, what the right reaction is for every
   kind of them (nothing is left out of the count) and which result means yes, and it is committed
   before the run (decisions 0015 and 0019 are the examples).
5. Paid work (GPU, every run that calls Claude): write the cost estimate with its inputs and
   wait for a yes. Paid or not: before the run that counts, someone who did not write the script tries to break it, and a
   scripted run of it that costs nothing goes from the first line to the table, with bad cases in it.
6. Per criterion: a failing test, the code, the missing cases (`docs/testing.md`), `make ci`, a commit
   with explicit paths.
7. When a criterion passes, update its row in `docs/status.md` with the evidence (command, date,
   commit). A measured number goes to its results table with the command, the date and the model id.
   After a change of the chunks, the questions or a model, every number from before it is measured again
   or marked as old where it is quoted (`rg` for it).
8. All criteria pass: run the `audit` skill with an agent that did not write the code, close what it finds (its "Output" says what may
   stay open), link its report
   in the milestone's row of `docs/status.md`, and update the Status block of the README (`make ci`
   fails without both). Then `make ci-fresh` and the pull request (`CONTRIBUTING.md`, step 6).

## Stop

- A criterion cannot be written as a command: stop and ask how it will be checked. Nothing is built.
- A model id, API field or price cannot be confirmed from a source: stop and say what is missing;
  nothing that depends on it is written.
