# 0012 Tables are in the chunks, one line per row with its column names

## Status

Accepted (2026-12-27: the owner agreed to put the tables in the chunks; 2026-12-28: that the Allianz
assistance table stays out). The three tables with only paragraph numbers were left out while building
it. Corrected on 2026-12-28 after a reviewer
read the tables next to the PDF: the Allianz assistance table does hold facts of its own.

## Context

Docling keeps tables apart from the text, and the chunks were cut from the text only (decision 0010):
ten tables were in no chunk. Read on 2026-12-27, each next to the page of its PDF:

- **Five hold facts that are nowhere else.** The Generali limits (8 000 zł, 500 and 1000 km, 5 and 7
  days), the depreciation of parts by the age of the car (Allianz AC, twice, and PZU) and the variants of the Allianz AC.
- **Two are wrong in the publisher's PDF.** The Allianz assistance has three variants, its table two
  names, moved by one column: "Standard" gets the 650 km tow that § 12 gives "Plus", and "Podstawowy"
  gets Europe, when § 4 says Poland only. § 10–12 have the towing, repair, tyre, battery, fuel, hotel
  and medical limits right. Only the table has these, all for "Plus": 9 days of a hired car after an
  accident (§ 12.6 says 4 if Allianz towed the car, 9 if it needed no tow), 4 days per breakdown, and
  the class of the hired car for class A, vans and 7–9 seats.
- **Three hold only paragraph numbers** (the index the law requires: Allianz twice, UNIQA). Docling reads
  the one of Generali as loose text, so it stays in.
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

The comparison was a throwaway script; `make compare` repeated the last row (62 of 81) until the
chunks got the title of their chapter (decision 0010); the six questions still have their answer in the
first 5.

## Decision

Every row is one line that names its columns: "samochód zastępczy | Optymalny: 5 dni | Optymalny Plus:
7 dni". A merged cell names all the columns it covers. A table comes after the text right above it on
the page, in its column. Tables that would mislead are left out by page in `data/sources.toml`
(`skipped_table_pages`), with the reason next to them.

## Alternatives

- Cells without names: a chunk can hold a row without the header, and "5 dni" does not say for which
  variant. Two of the six answers were lower.
- Docling's Markdown table: the header is one line at the top, with the same problem after a cut.
- Correcting the names in the Allianz table: the answer would cite a page that says something else, and
  on the hired car the table and § 12.6 contradict each other whatever the names are.
- Docling's order: see above, the right number for the wrong case.

## Consequences

- 624 chunks by heading instead of 619, before the chapter titles. No quote is cut any more, also by size (q019 was, decision 0010).
- A new document needs its tables read next to the PDF: nothing can tell that a publisher moved a column.
- For a "Plus" customer of Allianz whose car was towed after an accident § 12.6 gives 5 days less than the table.
  That sentence is marked as `disputed` in `data/sources.toml`: an answer that needs it is not given, and the
  assistant offers a person. The days after a theft and a breakdown are the same in both places. Checked on
  2026-12-28 with the whole service, three times each: four questions about the accident got no answer, and four
  next to them (theft, no towing, "Standard") the right number of days (`experiments/disputed_terms.py`).
- Docling reads one table as loose text (Generali, page 17, the limits of rehabilitation): the limits are
  there, in the right order, but not joined to their column names.
- One cell is empty in the PDF itself (Allianz AC, page 8: how the "ASO" variant settles a claim).
- The six questions were written with the tables in view. They show that a table can be found, not how
  often customers ask about one.
