# Testing

A test earns its place when it fails on a real bug and says which one. Coverage numbers are not a goal.

## What a good test here does

- **Asserts an outcome, not a call.** The status, the value, the text a user sees, the time it took.
  Not "the mock was called".
- **Fails on the bug it guards.** When you add a test, break the code it protects for a moment and
  watch it fail (for example: put `str(exc)` back into the health report and see the leak test fail).
  The lines that most often survive: a setting passed through (a deadline), a status check
  (`raise_for_status()`), a cleanup (`aclose()`). An end-to-end test of a hook proves the hook ran
  (`git revert --no-edit` never runs commit-msg).
- **Names the rule in its name:** `test_hanging_probe_times_out_within_the_deadline_and_is_cancelled`.
- **Uses fakes for rules, real services for wiring.** Unit tests prove the runner's rules with fake
  probes; integration tests prove that each real client keeps them (it answers, and it yields to the
  event loop so a deadline can stop it).
- **Is deterministic and fast.** No sleeps that wait for something to happen; timing assertions have
  wide margins (a 0.1 s deadline is asserted as "under 1 s").
- **Covers the allowed path too** for every guard: a guardrail that blocks normal work gets switched off.

## What we do not test

Framework behaviour (FastAPI routing, pydantic defaults), trivial wrappers and field-by-field mapping.

## Kinds and how to run them

| Kind | Folder | Needs | Command |
|---|---|---|---|
| Unit | `tests/unit/` | nothing | `make test` |
| Guardrails | `tests/repo_tools/` | git | `make test` |
| Integration | `tests/integration/` | `make up` | `make test-integration` |
| Golden set (from M1) | `tests/` | nothing (schema, counts) | `make test` |
| Quotes and chunks in the corpus (from M1) | `tests/corpus/` | `make corpus` | `uv run pytest -m corpus` |
| Evaluation (M6) | `eval/` | API keys, budget approval | by label in CI |

`pytest` runs with `filterwarnings = error`, `--strict-markers` and `--strict-config`: a warning, an
unknown marker or a config typo fails the run. `pytest-timeout` stops any test after 30 s, so a
client that blocks the event loop fails its test instead of hanging the run.

## Retrieval and model code (M1 onwards)

- Metrics (recall@k, MRR, nDCG@k) are tested on small hand-computed cases before any real run.
- A model-dependent result is never asserted as an exact number in unit tests; it goes to a results
  table produced by a script, with the command, the date and the model id.
