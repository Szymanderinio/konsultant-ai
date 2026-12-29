# 0010 Chunking: at most 450 tokens, an overlap of 90, cut from Docling's JSON

## Status

Accepted (2026-12-26, reviewed with the owner). The overlap was measured again on 2026-12-28 on the search of
the service, and 90 stays (below). Tables: changed by
[0012](0012-tables-in-chunks.md), so the counts below are from before it. Docling's order: since
2026-12-28 a heading it read too late goes back to its place on the page (nine in the Generali terms).
Changed on 2026-12-28 with the owner: cut by heading, every chunk starts with the title of its chapter
(below).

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

### The title of the chapter (2026-12-28)

Cut by heading, 3 of the 35 chunks of § 10–12 of the Allianz assistance said which variant they were
about, so "650 km" could be read as anybody's. Every chunk now starts with the headings that open its
chapter ("§12. Wariant Assistance Plus"), inside the 450 tokens. All chunks of those paragraphs name
their variant, and the questions with the answer in the first 5, of 81, are:

| Title in the chunk | bge-m3 | e5-large |
|---|---|---|
| none | 62 | 58 |
| the chapter (`make compare`) | 66, all 81 in the first 50 | 59 |
| the chapter and the name of the variant from the subheading | 63 | 55 |
| the chapter and every subheading | 63 | 54 |

- 62 to 66 is 6 questions gained and 2 lost, which chance can give (sign test, p = 0.29). The reason for
  the title is the name of the variant.
- The last two rows, and "none", come from a throwaway script, whose own count for the chapter is 65. The
  last row was measured before the fix in the next point.
- Docling took 32 lines with only a chapter number for plain text (30 in the PZU terms, 2 in Generali).
  Their chunks would have got the title of another chapter; such a line is now a heading.
- Only UNIQA names its variants in subheadings of one chapter (§ 3), so 6 of the 39 chunks there name
  one. With the name in the searched text, a question like "can I buy VIP Extra?" brings five
  descriptions of VIP and pushes out the paragraph that says who can buy it (q072, q074, both models).

### The title is only the title (2026-12-28, found by the audit of M3)

31 of the 634 chunks had more than their chapter in the title. "§ 9" of Allianz AC opens with a subsection
about theft, so every chunk of it, also about total loss, started with "in case of theft"; chapter 12 of
Generali said "towing" everywhere, and chapter 10 of the statute started with the title of chapter 9, which
has no text. Now the title of a "§" ends at the line with its number, the title of a "Rozdział" ends before the
first numbered subsection, and a chapter without text is a chunk of its own.

Measured on the search of decision 0017 with the reranker, answers in the first 5 of 122, more is better. The
rule was written first: the repair goes in because the title was false; the third row only if better than the
second with p < 0.05. It is in this repository only together with the result, like the rule for the overlap below.

| Title | first 5 |
|---|---|
| before the repair | 107 |
| repaired | **108** (1 gained, 0 lost) |
| repaired, and the name of the subsection in each of its chunks | 105 (1 gained, 4 lost against the repair) |

[Docling's own chunker](https://github.com/docling-project/docling/blob/main/docs/concepts/chunking.md) puts all
headings above a chunk into its text, which is the third row. On these documents it finds no more, here and in
the table above.

### The overlap on the search of the service (2026-12-28)

The first measurement was on 75 questions and the embeddings alone, before the tables and the titles. Again on
the search of decision 0017 with the reranker, 122 questions, answers in the first 5, more is better. Rule: 90
stays unless 0 or 180 is better with p < 0.05 (exact sign test). It was written before the first run, in the owner's
notes; in this repository it came in together with the result.

| Overlap | Chunks | Quotes cut | first 5 | Against 90 |
|---|---|---|---|---|
| 0 | 597 | 2 (q005, q030) | 102 | 0 gained, 6 lost, p = 0.031 |
| 90 | 634 | 0 | **108** | |
| 180 | 731 | 0 | 105 | 0 gained, 3 lost, p = 0.25 |

90 stays: without an overlap the search finds clearly less, and a longer one finds no more
(`experiments/search_settings.py overlap`, on the repaired titles; before the repair 101, 107 and 104).

## Alternatives

- Overlap 0: finds 3.5 questions fewer on average and cuts up to 7 answers.
- Overlap 180: finds no more than 90 on average, with up to a third more chunks and more repeated text for the
  answering model to read. It would keep the one quote whole that cutting by size loses (q019).
- Chunks of 225 tokens: 48 and 49 hits against 48 and 54 (by size and by heading, e5-large), measured
  on a prototype of these chunkers (not in the repo, so these numbers cannot be repeated from it).
- The section heading repeated in every chunk of the section: +3 for e5-large, 0 for bge-m3, -6 for
  Qwen3 on the same prototype; no gain that holds across models.

## Consequences

- The name of the variant is kept beside the text, in the field `variant` (agreed with the owner on
  2026-12-28): the search does not read it, the reranker does (decision 0015), and the model that writes
  the answer will (M4). It is the "WARIANT" heading of UNIQA (33 of the 39 chunks of § 3 do not say it in the text) or the "ROZDZIAŁ" of
  PZU, which joins eight insurances in one document (46 of the 105 chunks about one of them do not say
  which: "Suma ubezpieczenia wynosi 4 000 000").
- Open: 9 of the 56 Generali chunks about one of its four insurances do not name it. Two of the four names
  are plain text for Docling, so a rule for them needs its own look.
- One question of 75 is 1.3 percentage points: a difference of one or two questions is a tie.
- The overlap was chosen on the same 75 questions the table of the time reported, and no questions are held
  out: read the table as a comparison of the variants, not as the accuracy on new questions.
- The number of a list item ("1)") is not in the chunk. A citation down to the point (M4) has to take
  it from the `marker` field of the JSON.
- Docling keeps tables apart from the text, so at first none was in the chunks. They are since decision 0012.
