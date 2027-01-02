# Testing

A test earns its place when it fails on a real bug and says which one. Coverage is not a goal: it says
that a line ran, not that anyone looked at the result. On 2026-12-26 the tests ran 94% of the drafting
script, and a run with the wrong model, prompt or schema would have passed.

## What a good test here does

- **Asserts an outcome, not a call.** The status, the value, the text a user sees, the time it took.
  Not "the mock was called".
- **Fails on the bug it guards.** When you add a test, break the code it protects for a moment and
  watch it fail (for example: put `str(exc)` back into the health report and see the leak test fail).
  The lines that most often survive: a setting passed through (a deadline), a status check
  (`raise_for_status()`), a cleanup (`aclose()`). An end-to-end test of a hook proves the hook ran
  (`git revert --no-edit` never runs commit-msg). Read why it is red: it can be red for something
  else. For more than one bug use `tools/planted_bugs.py`: it works on a copy, runs the copy without
  a bug first, and asks which test has to see each bug.
- **Takes the past from the past.** A saved conversation, an old table or a file of an earlier version
  is recorded by running the earlier code (`tests/unit/saved_by_m7.json`), never made by the code
  under test with a field taken out: the new code puts the field back, and the test is green
  whatever the code does.
- **Has something to check.** A check inside a loop says nothing about an empty list, so the list is
  checked first. An empty list of parameters fails the run (`empty_parameter_set_mark`).
- **Has fakes that remember what they were given.** A fake that swallows its arguments (`**_`) lets a
  wrong model, prompt or key through. Where the program pays, publishes or answers another program,
  assert what leaves it: the request, the table with its column titles, the hook's output.
  What a fake returns comes from a run of the real thing, not from what it should have returned.
  A library that the other tests replace has one file that runs it for real against a small server on the event
  loop of the test (`tests/unit/test_gateway.py`): a blocking call inside the library then hangs the test.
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
| Unit, and the shape of the golden set | `tests/unit/` | nothing | `make test` |
| Guardrails | `tests/repo_tools/` | git | `make test` |
| Integration | `tests/integration/` | Docker (the command starts the services) | `make test-integration` |
| Quotes, chunks, tables and Polish word forms on the real documents and model | `tests/corpus/` | `make corpus` (the command downloads the model) | `make test-corpus` |
| The gate: 20 questions to the real model | `eval/gate.jsonl` | `make corpus`, a Claude key, about 0.25 USD | `make gate`, or the label `gate` on a pull request |

`pytest` runs with `filterwarnings = error`, `--strict-markers` and `--strict-config`: a warning, an
unknown marker or a config typo fails the run. `pytest-timeout` stops any test after 30 s, so a
client that blocks the event loop fails its test instead of hanging the run.

## What the tests pin

| Net | What it pins | Tests |
|---|---|---|
| Unit | readiness rules, hash-checked downloads, chunkers, tables, Polish word forms, the rules of the test questions, ranking metrics by hand and against scikit-learn, both comparisons on tiny documents, the sign test against SciPy, what the reranker reads and the order it gives, the paid drafting request, how a passage is cut into numbered sentences and items, never at a comma, the check of a streamed reply, the marks of the answers, `POST /answers`: a backup model, a failing model left alone for a while, deadlines, a customer who leaves, the sentence without an answer, terms that contradict themselves, what the trace keeps; what LiteLLM really sends to a provider; the rules of the agent whatever the model writes: the yes before a claim, when a consultant is offered and when connected, failures in a row, the token budget, a history that only grows; `/conversations` and its fixed sentences; the marks of `make compare-agent` and `make hand-offs`; the judge: its sets, its agreement, no mark is not a good mark, an exam that waits for every label and a commit and is read once; the gate, its fixed passages and a reply that is too slow; a batch asks the same as a live call and keeps what came; the filters for attacks: the word rule, a long text read in windows, the threshold and the rule that chooses, no run before the texts are committed; the filter next to a conversation: an alarm, a check that failed or was cancelled is named, nobody waits for it; the filter for harm: no word and no tool before its verdict, what a crisis and a threat get, a check that failed gives the numbers to call and no answer; the masking: examples, random numbers of each kind, the known mistakes, no PESEL, NIP, phone or plate in a request, a trace, a log or a saved step, and a message that cannot be masked is read by nobody and gets the numbers to call; the filters for harmful messages and the models that sort: which model reads which messages in which words, the marks, the rule that chooses, a saved answer belongs to every word that was asked; how a number is counted in a transcript | 1327 |
| Guardrails | the agent hook, git hooks, audit clock, docs check, links on GitHub, agent settings: refused and allowed cases | 485 |
| Integration | each real client (Qdrant, Redis, Postgres) answers and yields to the event loop; search by meaning, by words and by two joined lists, in the same order every time, never outside the insurer's documents; the four searches that are compared; the search of the service, with its models off the event loop; a new index replaces the old one only when it is whole; the agent on real tables: no claim without a yes, two answers at the same moment, a restart between the question and the yes, more customers than connections, a query that hangs, the originals of a phone and a plate only for the consultant of that conversation; a new column in a database that has rows, a step that breaks, two copies that start together | 61 |
| Corpus | on the real documents, locally: every quote on its page and whole in a chunk that knows the page, every citation one piece of its document, no chunk over 450 tokens, chapters in order and every variant of Allianz assistance named in its chunks, every table under the sentence that announces it, the sentences marked as contradicted, the real Polish model | 35 |

Counted with `uv run pytest --collect-only -q -m "integration or not integration" tests/<folder>`;
`make docs-check` fails when a number here differs from that count.

## Retrieval and model code

- Metrics (recall@k, MRR, nDCG@k) are tested on small hand-computed cases before any real run.
- A model-dependent result is never asserted as an exact number in unit tests; it goes to a results
  table produced by a script, with the command, the date and the model id.
