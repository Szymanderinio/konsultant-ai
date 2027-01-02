# Status

One row per milestone of [`spec.md`](spec.md). A milestone is done when every acceptance criterion
passes; the row then names the commit. An open item waits for the milestone in front of it, or is a **Limit:** a
known weakness that no milestone removes.

| Milestone | State | Evidence |
|---|---|---|
| M0 Foundation | done | `make ci` and `make test-integration` green, 2026-12-21, `9fe5330`; first audit in [`audits/2026-12-21.md`](audits/2026-12-21.md) |
| M1 Corpus and golden set | done | `make corpus`, `make test`, `pytest -m corpus` green, 2026-12-22, `58b6506`; decisions 0007–0008 accepted; audited with M2 in [`audits/2026-12-26.md`](audits/2026-12-26.md) |
| M2 Chunking and embeddings | done | `make ci`, `pytest -m corpus` and `make compare` green, 2026-12-26, pull request 1; table in [`measurements.md`](measurements.md); decisions 0009–0011 accepted; audit in [`audits/2026-12-26.md`](audits/2026-12-26.md) |
| M3 Hybrid search and reranking | done | `make ci`, `make test-integration`, `make test-corpus`, `make compare` and `make compare-search` green, 2026-12-28, pull request 3; tables in [`measurements.md`](measurements.md); the search for M4 chosen (decision 0017); decisions 0012–0015 and 0017 accepted; audit in [`audits/2026-12-28-2.md`](audits/2026-12-28-2.md) |
| M4 Answering service | done | `make ci`, `make test-integration`, `make test-corpus`, `make compare-search` and `make compare-answers` green, 2026-12-28, pull request 5; table in [`measurements.md`](measurements.md); `experiments/disputed_terms.py`; decisions 0018 and 0019 accepted; audit in [`audits/2026-12-28-3.md`](audits/2026-12-28-3.md) |
| M5 Agent | done | `make ci`, `make test-integration`, `make test-corpus` and `make compare-agent` green, 2026-12-29, pull request 6; table in [`measurements.md`](measurements.md); `experiments/agent_history.py` and `two_yeses.py`; decision 0020 accepted; audit in [`audits/2026-12-29.md`](audits/2026-12-29.md) |
| M6 Evaluation | done | `make ci`, `make test-integration`, `make test-corpus`, `make compare-answers` and `make compare-agent` green, 2026-12-30, pull request 8; tables in [`measurements.md`](measurements.md); the gate and the batch run (decision 0021); the judge passed its exam: kappa 0.93, 1 of 16 bad answers let through (0022, proposed); Bielik does not answer customers (0023); hand-offs passed in the third run: 39 of 40 hold every fact, 0 with a number that nobody said; 0 of 191 quotes are cut, after an audit found 2; audited in [`audits/2026-12-30.md`](audits/2026-12-30.md) and [`audits/2026-12-30-2.md`](audits/2026-12-30-2.md). Moved to M9 by the owner: the second exam of the judge, and its reading of the answers of Sonnet |
| M7 Guardrails | done | `make ci`, `make test-integration`, `make test-corpus`, `make compare-guards`, `make compare-masking`, `make compare-agent`, `make hand-offs` and `make gate` green, 2026-12-31, pull request 9; tables in [`measurements.md`](measurements.md); decisions 0024 and 0025 accepted; audit [`2026-12-31`](audits/2026-12-31.md) |
| M8 Experiments | done | `make ci-fresh`, `make test-integration` and `make test-corpus` green, 2027-01-01, pull request 12; tables of `make compare-harm` and `make compare-sorting` in [`measurements.md`](measurements.md); `experiments/events_twice.py`, `new_column.py` and `harm_over_http.py`; decisions 0026, 0027, 0028 and 0030 accepted; audits [`2027-01-01`](audits/2027-01-01.md) and [`2027-01-01-2`](audits/2027-01-01-2.md). Added 2027-01-02: a message that could not be masked gets the numbers to call (0026). Moved to M10 by the owner: the recording for the measurement of speech (0029, proposed) |
| M9 GPU session | not started | |
| M11 Monitoring | not started | |
| M10 Demo | not started | |

## Open items

- **Limit:** No question names a paragraph or a point ("§ 12 ust. 3"). Customers hardly ever do: 2 of 14,698
  questions in [InsuranceQA](https://huggingface.co/datasets/rvpierre/insurance-qa-en), read on
  2026-12-27. The number of a list item is still not in its chunk (decision 0010), so a citation names the page
  and the sentence, not the point.
- **Limit:** 9 of the 56 Generali chunks about one of its four insurances do not say which one (decision 0010).
- **Limit:** The chosen search misses 14 of 122 answers, 8 of them among the 15 questions about the statute; for 11 of
  the 14 the chunk is not in the first 20 ([`measurements.md`](measurements.md), decision 0017).
- **Limit:** The answers are not always short, as the spec wants: `make compare-answers` counts those with a sentence over 30
  words. A change of the prompt is measured first, with a rule for the count and for the good replies.
- **Limit:** The owner has read 10 of the 137 questions with their quotes (2026-12-28, `eval/README.md`), the sample agreed
  before publication; no person has read the others.
- **Limit:** "Ile mam dni na zgłoszenie stłuczki z AC?" gets "I can't find it" with the right passage among the five (s13, 4 of 4
  runs on 2026-12-29, 2 and then 1 of 4 on 2026-12-30, 2 of 4 on 2026-12-31). Questions of this kind need a larger golden set, which no milestone has yet; the prompt is not changed for one of the 20.
- **Limit:** M6, answers that the terms do not hold: the golden set has 15 such questions and Sonnet answered none of them.
  0 of 15 still allows up to 22% (95% interval); 60 more questions without a slip would bring that down to 5%.
  4 conversations of 20 end with a consultant, so the 80 of 80 good hand-offs of M5 rest on 4 that ask for one.
- **Limit:** M6, the words of the rubric: [`spec.md`](spec.md) calls an answer bad when it leaves out *something* that changes what the
  customer gets or has to do; the rubric names only a *condition*. Words that say the same as the spec were tried and not kept,
  because politeness then moved one mark too many ([`measurements.md`](measurements.md)). An omitted limit is what this judge may miss.
- **Limit:** 83 of 191 quotes start in the middle of a list and do not show the sentence before it, such as "We do not pay for damage:"
  ([`measurements.md`](measurements.md), 2026-12-30). A quote of the item with that sentence is not one piece of the terms, so it
  needs a design first. Any new cut means that every answer is asked again, about 5 USD.
- **Limit:** At least ten sentences of the terms can still be cut where a column or a page breaks them ([`measurements.md`](measurements.md)). None
  of the 191 quotes is; a change of the rule changes prompts, so it is measured with the next one.
- **M11:** An index built before the shape of its points changed breaks every search with a `KeyError`, and `/health/ready` says ready: a
  customer hears "I can't answer now" until `make index` runs.
- **M11:** `/health/ready` says ready on a database without our tables, and `POST /conversations` then ends with an error.
- **Limit:** In the count of numbers "since 3.12 480 zł" reads as 12480; no hand-off had it.
- **M9:** The judge of M6 has not been tried on mistakes of Sonnet, and it has not read the answers of Sonnet: both are in M9, on the
  rented GPU, and decision 0022 stays proposed until then.
- **Limit:** Masking: the known mistakes are listed in decision 0025, and each has a unit test. A change of a rule needs new messages, because all 1100
  have been read. Two of the four marks are at their limit, so the next set can fail without any change.
- **M11:** The originals of phone and plate numbers are kept for good: no job deletes them. A consultant reads them in the view
  `for_consultant`; there is no page.
- **M11:** Alarms of the filters for attacks and for harm, and the messages that they could not check, are in the log and in Langfuse, and nobody is told.
- **Limit:** A summary for the consultant can hold a number that nobody said: 3 of 12 after a crisis or a threat (`experiments/harm_over_http.py`, 2027-01-01), the
  telephone number of another help line. In the 40 of `make hand-offs` no one did.
- **Limit:** The 20 conversations of `make compare-agent` ran on 2026-12-31, before the filter for harm and before code connected a customer at a yes, and the command does not pass the filter. The filter was
  tried in other conversations ([0026](decisions/0026-harmful-messages.md)). Another run costs 1.25 USD.
- **Limit:** The service sends no events. One task for a message that comes twice is shown only in `experiments/events_twice.py`
  ([0027](decisions/0027-events.md)).
- **M9:** `make compare-answers` still asks Bielik 7B on the laptop, which does not answer customers (0023). Bielik 11B on the card takes its row.
- **Limit:** The filter for harm has four rare gaps, three when the customer leaves before the verdict and one when two saves fail ([0026](decisions/0026-harmful-messages.md)).
- **Limit:** When Postgres fails the masking of a message and then does not give the conversation either, the message is refused with 503 and without the
  numbers to call ([0026](decisions/0026-harmful-messages.md)).
- **Limit:** A hand-off is a row in a table, and no consultant reads it: a customer in a crisis gets the numbers 112 and 116 123 and nobody else. The project has
  no consultants.
- **Limit:** The filter for harm calls 2 of 40 figures of speech a crisis and 1 of 300 ordinary messages a threat; the owner accepted both
  ([0026](decisions/0026-harmful-messages.md)). A change of its question needs new messages, because all have been read.
- **M9:** LiteLLM 1.116.0 and Langfuse 5.4.0 wait for `make gate` (about 0.25 USD): the tests are green with both ([audit](audits/2027-01-01.md)). It is
  run once, just before the session, with the versions of that day.
- **M10:** Speech is not measured: `experiments/speech.py` is ready and waits for ten sentences read by the owner ([0029](decisions/0029-speech.md)).
- **M11:** The label of what a customer wants is chosen (basal-3.0-mini, decision [0028](decisions/0028-sorting.md)) and nothing in the service asks for it.
- **M9:** basal-3.0-mini was measured as the 8-bit version for Apple Silicon. The version for an NVIDIA card has not read the 300 messages.
- **Limit:** `check_policy` tells the car and the dates of any policy to anybody who types its number. No filter closes that: it needs
  a check of who is asking.
