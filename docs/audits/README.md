# Audits

A periodic quality audit, run with the `audit` skill. Each audit is one dated report here
(`YYYY-MM-DD.md`; a second one the same day is `YYYY-MM-DD-2.md`). `make ci` fails when more than 20 commits have landed since the last report
(`tools/audit_due.py`), and when a milestone is marked done in `docs/status.md` without a link to its
report (`tools/docs_check.py`), so the audit cannot be skipped by forgetting it.

An audit reads the code and the docs as they are, not the diff, and reports findings with their fix:
fixed in the same session (with the commit). Only what a coming milestone takes, or what nobody will remove (a **Limit:**), becomes a
row in `docs/status.md` "Open items".
