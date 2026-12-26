# 0007 Corpus: six public documents, Docling without OCR, text per page

## Status

Accepted (2026-12-22, reviewed with the owner).

## Context

M1 needs 5–8 public documents covering OC, AC and assistance, converted to text that keeps headings
(chunking by headings is one of M2's strategies) and the page of every passage (the golden set cites
a page). Read and measured on 2026-12-22:

- OC has no insurer terms: its rules are the statute, so the OC document is the consolidated act
  (Dz.U. 2026 poz. 783). AC and assistance come from Allianz, PZU, Generali and UNIQA; every URL
  and SHA-256 is in [`data/sources.toml`](../../data/sources.toml). Each PDF has a text layer
  (`pdftotext` reads it); the UNIQA file is AES-encrypted with copying allowed.
- Docling 2.159.1 (MIT) with default settings failed in its OCR stage: RapidOCR's checkpoint does not
  load under torch 2.16 (`torch.load` with `weights_only=True`). With `--no-ocr` the six documents
  convert in 64 s on the M3 Pro (`time make corpus`), the encrypted one included, with headings and
  tables in the Markdown.
- Docling's Markdown has no page numbers; its JSON export gives every text item a `page_no`.

## Decision

`make corpus` downloads each document, refuses it unless its SHA-256 matches, and converts the folder
with the Docling CLI with OCR off, to Markdown (for people) and JSON (for the chunkers,
decision 0010), from which `<id>.pages.json` keeps the text of each page. Docling runs in a subprocess from a separate `corpus`
dependency group, so the package never imports it and CI never installs torch.

## Alternatives

- `pdftotext`: fast, but drops headings and tables, which M2's heading-based chunking needs.
- PyMuPDF: good layout, but AGPL-3.0 licensed.
- Docling with OCR: fails today and is not needed for PDFs with a text layer.
- Importing Docling in the package: CI would install torch with its CUDA wheels on Linux.

## Consequences

The corpus is reproducible from `data/sources.toml` alone, and a changed upstream file fails loudly
instead of shifting every result. A scanned PDF without a text layer would need OCR: revisit then.
The documents stay out of git (`data/raw/`, `data/converted/`), so the quote test runs locally only.
