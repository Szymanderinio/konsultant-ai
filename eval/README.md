# Golden set

[`golden.jsonl`](golden.jsonl): 90 items for M1 (docs/spec.md). 60 answerable questions in Polish,
15 in English about the Polish documents, and 15 in Polish that the corpus does not answer. Each
answerable item gives the document, the page and a verbatim quote that answers it, a short reference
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

## Limits

- The reviews were done by agents. The owner decided the insurer rule; no person has read all 90
  items against the documents yet.
- No question names a paragraph or a point ("§ 12 ust. 3"), so this set cannot show whether a search
  finds one.
- The set reflects what the drafting model found worth asking; the reviews checked each item, not
  that every clause of every document is covered.
- Two reference answers use a fact from a neighbouring page that the one-page quote cannot hold:
  q002 (the policy does not renew if the premium is unpaid, statute p. 12) and q040 (a local tow is
  refunded on a motorway, PZU p. 16).
