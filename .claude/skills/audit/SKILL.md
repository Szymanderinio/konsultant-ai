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

1. **Gates:** `make ci-fresh` and `make test-integration` pass. The first one has no `data/`, like GitHub, so a test that
   needs a model from this disk fails there. Any `# pyright: ignore`, `# noqa` or
   per-file ignore added since the last audit has a reason next to it, or goes.
2. **Tests,** in this order:
   - **Scenarios.** For every criterion of the milestone and every path that changed, write what can happen before opening a test: the
     usual case, the edges, each dependency that fails or is slow, two at once, somebody who leaves in the middle, a restart, a
     database that already has rows. Name the one test that would go red for each; two tests that hold half of it each do not count.
     For a dependency that fails, say what the customer sees then, what it costs them, and what their next message gets; a rule copied from another part is asked anew.
     A scenario without a test is a finding, also when every line is covered: try in a copy what the code does, then write the test.
   - **Tests that exist.** In each test file changed since the last audit pick the most important test, break the code it guards for a
     moment, and confirm that it fails (then restore). Report any test that did not.
   - **Wires.** The same for what joins the parts: the loop behind every number in `docs/measurements.md`, with the filter, the settings
     and the prefixes it passes on; and what the app passes to each part, what it closes, what a failure does. Pure functions with good
     tests hide an untested loop.
   - **More than one bug:** `uv run python tools/planted_bugs.py bugs.json`, never a script of your own (on 2027-01-01 one forgot the
     run without a bug, and 3 of its 6 "caught" were false). Read the reason of each "seen" and every "NOT SEEN": some of them are
     wording, a bug that changes nothing, or the wrong test named. `tests/repo_tools` needs `.git`, which a copy does not have.
   - **Tests about the past** (a saved conversation, an old table): the past has to be a recording of the old code. Look for a patch
     of our own functions that build a state: `rg "setattr\((\w+_module|steps|store)" tests`.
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
   matches the code; `CLAUDE.md` rules still describe how work is done; module docstrings match. After a change of what a customer
   gets, `rg` the words of the old behaviour in `docs`, `README.md` and the docstrings. A number from somebody else's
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
11. **Code quality and speed** of what was added since the last audit (`git diff <commit of its report> -- src tools`), by a reader
   who did not write it and gets the diff as a file:
   - Simpler: what cannot be followed at once; what is more general than today's need; what the repository, the standard library or
     a dependency has already; the same code twice; code that nothing calls; a name or a docstring that no longer fits.
   - Faster and cheaper, where a customer waits: the queries, the calls of a model and the tokens of one message; what runs one after
     another and could run together; what is computed again for every message; a query that reads a whole table (`explain analyze`).
     Scripted models wait as long as the real ones were measured to: with ones that answer at once every order looks good.
   - Slower elsewhere: the commands that use a changed function run before and after. A lock of 2027-01-01 made `make compare-agent`
     almost twice as slow, and no test was red.
   Speed is corrected only with a measurement before and after on the same data; without a gain the simpler code stays. A change of
   shape keeps the behaviour: the same tests are green before it and after it.

## Output

`docs/audits/YYYY-MM-DD.md` (a second audit that day: `YYYY-MM-DD-2.md`): findings, each with its fix (the commit). "Can wait" is
not a reason to leave one: what can be fixed in the milestone is fixed before it is called done. A finding stays open only when a coming
milestone takes it, and then `docs/spec.md` names it there, or when nobody will remove it (a **Limit:**). Both are rows in `docs/status.md`
"Open items"; the owner is told about each new one. After the fixes one agent reads their diff, and what it finds is fixed too. Another
round is for the owner to decide: a new reader always finds something. Before the push, `git log <last commit that was read>..HEAD -- src tools`
names what nobody has read: a change that came later, also one that the owner asked for, gets one reader. Commit the report: that resets the clock in `tools/audit_due.py`.

## Stop

`make ci` fails for a reason the audit cannot fix in its own scope: write the report with that finding
first, commit it, and tell the user; do not weaken a gate to get green.
