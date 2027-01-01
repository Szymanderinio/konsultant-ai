---
name: audit
description: The periodic quality audit of konsultant-ai — reads the code, tests and docs as they are, fixes what it can, records the rest, and writes the dated report that resets the audit clock in make ci. Use when make ci says "audit due", at the end of a milestone, or when asked to "audit the repo" or "check quality".
allowed-tools: Read, Glob, Grep, Edit, Write, Bash
---

# Audit

Reads the repository as it is (not the last diff). Prefer an agent that did not write the code under
review: it reads what is there, not what was meant. Give it a finished copy of the repository; when it
has written nothing for ten minutes, look at its last command.

## Checklist

1. **Gates:** `make ci` and `make test-integration` pass, and `uv run pytest` also in a copy made of `git ls-files`: it has
   no `data/`, like GitHub, so a test that needs a model from this disk fails there. Any `# pyright: ignore`, `# noqa` or
   per-file ignore added since the last audit has a reason next to it, or goes.
2. **Tests:** for each test file changed since the last audit, pick its most important test, break the
   code it guards for a moment, and confirm it fails (then restore). Report any test that did not.
   Do the same to the wiring behind every number in `docs/measurements.md`: the loop that computes it, the filter,
   the settings and prefixes it passes on. Pure functions with good tests hide an untested loop.
   And to the wires between the parts of the service: what the app passes to each, what it closes, what a failure does.
   When a script does the breaking, on a copy: first the unbroken copy must pass (otherwise every
   "caught" is false), each run gets its own temporary folder, and only a failed test, a failed
   import or a hang counts as caught. Read what survives: most of it is wording or changes nothing.
   List behaviour without a test (a branch, an error path, a guard's allowed case).
3. **Guardrails:** try to get past each guard the way an agent might by mistake: a path
   (`/usr/bin/git`), a wrapper with options (`timeout 60 git ...`), `bash -lc`, a pipe into `bash`,
   a heredoc, a git option prefix (`--no-verif`). Every bypass found becomes a refused test case,
   every false alarm an allowed one, or a line in the known misses of decision 0005.
   The same for the masking of personal data, before a new set of messages is spent: a reader who wants to get a number through
   writes the forms of real customers, and whole classes by chance. A set shows only the forms of its writer.
4. **Async:** no blocking call on a request path; every external call under a deadline; clients
   created once and closed in the lifespan.
5. **Secrets and data:** no secret in history:
   `git log -p --all | uv run python -c "import sys; from tools.git_hooks.pre_commit import text_problems; print(text_problems(sys.stdin.read()))"`
   prints `[]`. Errors that leave the process carry no message text; raw data stays out of git.
6. **Corpus:** each table that was added or left out, and each question written since the last audit, is
   read next to the picture of its page. "The same is in § 12" is checked row by row.
7. **Docs truth:** every number in README and `docs/` has a command and a date; every claim about
   what a guard does names the cases, and each case is a test; `docs/status.md`
   matches the code; `CLAUDE.md` rules still describe how work is done; module docstrings match. A number from somebody else's
   page is read there again: the text says what it counts, and on which data. Every outside link of a changed document is opened: does it
   answer, and does the page say what we say it does? "Others do it so" names the part that they do: their code is opened and that part is
   looked for, not only the name of the tool.
   Cold start: give a fresh agent only the repository and ask it to plan the next milestone (files,
   layer, criteria, commands, cost, how it reaches `main`). Each wrong or missing answer is a defect of
   the docs.
8. **Decisions:** choices made since the last audit have a record; `Proposed` records older than a
   week are raised with the user.
9. **Lessons:** each lesson that happened twice became a test, a hook or a rule.
10. **Dependencies:** `uv tree --outdated --depth 1` and `uv lock --upgrade --dry-run`: list updates;
   upgrade only in its own commit with `make ci` green.

## Output

`docs/audits/YYYY-MM-DD.md` (a second audit that day: `YYYY-MM-DD-2.md`): findings, each with its fix (the commit). "Can wait" is
not a reason to leave one: what can be fixed in the milestone is fixed before it is called done. A finding stays open only when a coming
milestone takes it, and then `docs/spec.md` names it there, or when nobody will remove it (a **Limit:**). Both are rows in `docs/status.md`
"Open items"; the owner is told about each new one. After the fixes one agent reads their diff, and what it finds is fixed too. Another
round is for the owner to decide: a new reader always finds something. Commit the report: that resets the clock in `tools/audit_due.py`.

## Stop

`make ci` fails for a reason the audit cannot fix in its own scope: write the report with that finding
first, commit it, and tell the user; do not weaken a gate to get green.
