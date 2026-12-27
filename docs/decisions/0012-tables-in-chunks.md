# 0012 Tables are in the chunks, one line per row with its column names

## Status

Accepted (2026-12-27: the owner agreed to put the tables in the chunks). The five tables left out were
chosen while building it and are waiting for the owner's look.

## Context

Docling keeps tables apart from the text, and the chunks were cut from the text only (decision 0010):
ten tables were in no chunk. Read on 2026-12-27, each next to the page of its PDF:

- **Five hold facts that are nowhere else.** The Generali limits (8 000 zł, 500 and 1000 km, 5 and 7
  days), the depreciation of parts by the age of the car (Allianz AC, twice, and PZU) and the variants of the Allianz AC.
- **Two are wrong in the publisher's PDF.** The Allianz assistance has three variants, its table two
  names, moved by one column: "Standard" gets the 650 km tow that § 12 gives "Plus", and "Podstawowy"
  gets Europe, when § 4 says Poland only. The same limits are right in § 10–12.
- **Three hold only paragraph numbers** (the index the law requires: Allianz twice, UNIQA).
- **Docling puts a table after the whole list it interrupts.** The PZU percentages, which are for
  original parts in one variant, came after paragraph 5, and the Allianz ones for "Gotówka" under
  "Warsztat".

Measured with bge-m3 cut by heading, on the 75 questions from before and 6 new ones about tables:

| Rows in the chunks | The 75, in the first 5 | The 6 new ones: place of the answer |
|---|---|---|
| none | 56 | in no chunk |
| cells only | 56 | 1, 1, 1, 1, 3, 10 |
| column names before the cells, all tables | 55 | 1 for all six |
| column names before the cells, without the paragraph-number tables | 56 | 1 for all six |

The comparison was a throwaway script; `make compare` repeats the last row (62 of 81).

## Decision

Every row is one line that names its columns: "samochód zastępczy | Optymalny: 5 dni | Optymalny Plus:
7 dni". A merged cell names all the columns it covers. A table comes after the text right above it on
the page, in its column. Tables that would mislead are left out by page in `data/sources.toml`
(`skipped_table_pages`), with the reason next to them.

## Alternatives

- Cells without names: a chunk can hold a row without the header, and "5 dni" does not say for which
  variant. Two of the six answers were lower.
- Docling's Markdown table: the header is one line at the top, with the same problem after a cut.
- Correcting the names in the Allianz table: the answer would cite a page that says something else.
- Docling's order: see above, the right number for the wrong case.

## Consequences

- 623 chunks by heading instead of 619. No quote is cut any more, also by size (q019 was, decision 0010).
- A new document needs its tables read next to the PDF: nothing can tell that a publisher moved a column.
- One cell Docling left empty (Allianz AC, page 8: how the "ASO" variant settles a claim) gives no text.
- The six questions were written with the tables in view. They show that a table can be found, not how
  often customers ask about one.
