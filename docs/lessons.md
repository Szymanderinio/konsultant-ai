# Lessons

What went wrong, what it cost, and what now prevents it. The `wrapup` skill adds entries; the second
occurrence of the same lesson turns it into a test, a hook or a rule (the "Became" column).

| Date | What happened | Cost | Became |
|---|---|---|---|
| 2026-12-21 | A code comment claimed `TaskGroup` cancels probes on a cancelled request "unlike gather"; a script showed `gather` cancels its children too. | One wrong claim caught before commit | Rule 2 in `CLAUDE.md` (never guess: run it); the comment now states the real difference |
| 2026-12-21 | The bash guard refused `cp .env.example .env`: `cp` writes its last argument. | A false alarm caught by the "allowed" test list | `cp` checks sources only; both cases are tests |
| 2026-12-21 | Earlier project: an async FastAPI dependency used a sync database session and froze the event loop (26 of 139 end-to-end tests hung). | Not recorded | ruff `ASYNC` rules on; rule 5 in `CLAUDE.md`; integration tests prove each client yields to the loop |
