# Golden set

[`golden.jsonl`](golden.jsonl): 96 items, 90 from M1 (docs/spec.md) and 6 about tables from M3. 66
are answerable questions in Polish, 15 are in English about the Polish documents, and 15 in Polish are
not answered by the corpus. Each answerable item gives the document, the page and a verbatim quote that answers it, a short reference
answer, and the customer's `insurer`: retrieval searches that insurer's documents plus the OC statute
(decision [0008](../docs/decisions/0008-golden-set-drafting.md)). A question without an insurer, like
the 15 about the statute, searches all six documents.

`make test` checks the counts, ids, pages and insurer scope; `uv run pytest -m corpus`, after
`make corpus`, checks that every quote is on its page.

## How it was made (2026-12-22)

| Step | Who | Result |
|---|---|---|
| Draft | Claude Sonnet 5.6, `uv run python -m konsultant_ai.evaluation.draft --run` | 90 items; 372 306 input and 33 216 output tokens, **1.08 USD** ([`drafts/run.json`](drafts/run.json)); 90 of 90 quotes found on their page |
| Review 1, substance | an agent that did not draft | 2 wrong answers, 18 questions whose answer depends on the insurer |
| Review 2, coverage and form | another agent | 4 "unanswerable" questions the corpus partly answers, 37 insurer-dependent questions, 11 duplicates, 8 English answers saying more than the quote |
| Decision | the owner | insurer-dependent questions stay natural and get an insurer filter |
| Revision | an agent | every answer shortened to 1–2 sentences from the quote; 2 fixed; 10 replaced (4 unanswerable, 6 duplicates); 2 quotes extended |
| Verification | a fourth agent, then the Claude Code session that ran the reviews | 7 more doubts (a dropped condition, a minimum read as a limit, three questions missing the product) and 4 answers missing an exception (a payment deadline, a motorway tow), all fixed against the page text |

Of the 90 drafts, 10 (11%) were replaced, 10 had a wrong or incomplete reference answer, 3 questions
lacked the product they were about, and 37 needed the insurer to have one right answer; none of the
90 quotes was invented. The changes of the revision, with
the answer before and after, are in [`drafts/review-changes.jsonl`](drafts/review-changes.jsonl); the
verification then changed 8 answers once more (q002, q006, q015, q022, q027, q034, q040, q050); the raw drafts are in
[`drafts/golden-draft.jsonl`](drafts/golden-draft.jsonl).

## Six questions about tables (2026-12-27)

The drafting model read the text of the pages without the tables, so no question could be about one.
q091–q096 were written by the Claude Code session that put the tables into the chunks (decision
[0012](../docs/decisions/0012-tables-in-chunks.md)), each about a fact that is only in a table, and
checked against the page of the PDF. A quote from a table is its row as the chunks have it, with the
column names. No second agent and no person has reviewed them yet.

## Limits

- The reviews were done by agents. The owner decided the insurer rule; no person has read all 96
  items against the documents yet.
- No question names a paragraph or a point ("§ 12 ust. 3"), so this set cannot show whether a search
  finds one.
- The set reflects what the drafting model found worth asking; the reviews checked each item, not
  that every clause of every document is covered.
- Two reference answers use a fact from a neighbouring page that the one-page quote cannot hold:
  q002 (the policy does not renew if the premium is unpaid, statute p. 12) and q040 (a local tow is
  refunded on a motorway, PZU p. 16).
