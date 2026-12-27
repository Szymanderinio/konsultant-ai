# 0010 Chunking: at most 450 tokens, an overlap of 90, cut from Docling's JSON

## Status

Accepted (2026-12-26, reviewed with the owner). To be measured again in M3, when hybrid search and a
reranker change which chunks reach the first 5. Tables: changed by
[0012](0012-tables-in-chunks.md), so the counts below are from before it. Docling's order: since
2026-12-28 a heading it read too late goes back to its place on the page (nine in the Generali terms).

## Context

The model that writes the answer sees only the chunks the search puts first (5 of them), so an answer
has to be whole in one chunk, and that chunk has to be found. M2 compares cutting by size, by
paragraph and by heading; what they share is decided here. Measured on 2026-12-26 on the six
documents and the 75 answerable questions:

- **Size.** `multilingual-e5-large` reads at most 512 tokens, its prefix included; the other two models
  read more. One size keeps the comparison fair.
- **Overlap.** Chunks, and quotes that no chunk holds whole:

  | Overlap | by size | by paragraph | by heading |
  |---|---|---|---|
  | 0 | 408, 7 cut | 444, 1 cut | 587, 2 cut |
  | 90 | 503, 1 cut | 511, 0 cut | 619, 0 cut |
  | 180 | 669, 0 cut | 669, 0 cut | 704, 0 cut |

  Questions with the answer in the first 5, cut by size, by paragraph and by heading
  (`uv run --group embeddings python -m konsultant_ai.evaluation.compare --overlap N`):

  | Overlap | e5-large | bge-m3 | Qwen3 | Mean of 9 |
  |---|---|---|---|---|
  | 0 | 41, 50, 53 | 39, 47, 52 | 34, 38, 46 | 44.4 |
  | 90 | 47, 52, 54 | 46, 49, 56 | 40, 43, 44 | 47.9 |
  | 180 | 48, 54, 52 | 48, 49, 53 | 40, 40, 41 | 47.2 |

  For cutting by heading alone the overlap makes no clear difference to the hits (means 50.3, 51.3 and
  48.7), but without it two answers are cut. The share of the text of the first 5 chunks that repeats
  a higher one was 5.7%, 8.1% and 14.0% for bge-m3 and e5-large, counted by a throwaway script that is not in the
  repo.

- **Search time does not decide:** 300 queries in a local Qdrant took a median of 1.6 ms with 406, 503
  and 670 chunks.
- **Source.** In Docling's Markdown 9 of the 75 quotes are broken: the number of a list item ("- 1)")
  is inside a sentence that goes over into the list. In its JSON all 75 are whole.

## Decision

A chunk has at most 450 tokens, counted by the tokenizer of e5-large, and repeats up to 90 tokens of
the previous one, for all three ways of cutting. The chunkers read headings and paragraphs from
Docling's JSON. A quote that a chunker cuts counts as a miss.

## Alternatives

- Overlap 0: finds 3.5 questions fewer on average and cuts up to 7 answers.
- Overlap 180: finds no more than 90 on average, with up to a third more chunks and more repeated text for the
  answering model to read. It would keep the one quote whole that cutting by size loses (q019).
- Chunks of 225 tokens: 48 and 49 hits against 48 and 54 (by size and by heading, e5-large), measured
  on a prototype of these chunkers (not in the repo, so these numbers cannot be repeated from it).
- The section heading repeated in every chunk of the section: +3 for e5-large, 0 for bge-m3, -6 for
  Qwen3 on the same prototype; no gain that holds across models.

## Consequences

- One question of 75 is 1.3 percentage points: a difference of one or two questions is a tie.
- The overlap was chosen on the same 75 questions the README table reports, and no questions are held
  out: read the table as a comparison of the variants, not as the accuracy on new questions.
- The number of a list item ("1)") is not in the chunk. A citation down to the point (M4) has to take
  it from the `marker` field of the JSON.
- Tables are not in the chunks, because Docling keeps them apart from the text: 10 tables, among them
  the cover of each assistance variant and the depreciation by the age of the car. No quote of the
  golden set is in a table, so this loss does not show in the results.
