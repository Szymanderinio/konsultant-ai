# Lessons

What went wrong, what it cost, and what now prevents it. The `wrapup` skill adds entries; the second
occurrence of the same lesson turns it into a test, a hook or a rule (the "Became" column).

| Date | What happened | Cost | Became |
|---|---|---|---|
| 2026-12-21 | A code comment claimed `TaskGroup` cancels probes on a cancelled request "unlike gather"; a script showed `gather` cancels its children too. | One wrong claim caught before commit | The script is `experiments/asyncio_cancellation.py`; the comment states the real difference |
| 2026-12-21 | The bash guard refused `cp .env.example .env`: `cp` writes its last argument. | A false alarm caught by the "allowed" test list | `cp` checks sources only; both cases are tests |
| 2026-12-21 | Earlier project: an async FastAPI dependency used a sync database session and froze the event loop. | 26 of 139 end-to-end tests hung | Seen before in that project, so a mechanism from day one: ruff `ASYNC` rules, rule 5 in `CLAUDE.md`, integration tests that prove each client yields to the loop |
| 2026-12-21 | The bash guard asked before `runpodctl create`, a command shape written from memory; the runpodctl README uses `runpodctl pod create`. Found by the first review. | The paid-GPU guard would never have fired | The guard matches the documented commands (current and legacy, from the runpodctl `docs/` folder), with a link; second wrong-from-memory claim today, so rule 2 now names CLI syntax |
| 2026-12-21 | An independent review got past the bash guard with forms its tests did not list: a path (`/usr/bin/git`), a wrapper with options, `bash -lc`, a pipe into `bash`, git option prefixes (`--no-verif`), `GIT_CONFIG_*` variables. The rewrite of the same day had also reopened `cat < .env`. It also refused ordinary heredoc commit messages. | The guard looked complete because its tests listed only the forms its author thought of | Every probe from the review is a test case; the audit skill now tries bypasses on each guard (step 3) |
| 2026-12-21 | Three bugs survived the whole suite: a hard-coded deadline instead of the setting, a dropped `raise_for_status()`, a dropped `aclose()`. Found by breaking lines on purpose. | A Qdrant answering 503 would have been reported ready | A test for each; `docs/testing.md` names these as the lines that most often survive |
