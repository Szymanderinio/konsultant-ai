"""Build the corpus: download each source, refuse it unless its SHA-256 matches, convert it.

Conversion runs the Docling CLI from the `corpus` dependency group in a subprocess, so the package
never imports Docling (and its torch) and CI does not install it. OCR is off: every source has a
text layer, and Docling's OCR model failed to load with torch 2.16 (decision 0007).
Per document it writes `<id>.json` (the chunkers read it), `<id>.md` (for people) and
`<id>.pages.json` (the text of each page), which the golden-set test uses to check that a quote is
on its page.
Run: `make corpus`.
"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import cast

import httpx

from konsultant_ai.corpus.blocks import page_of
from konsultant_ai.corpus.sources import Source, load_sources
from konsultant_ai.corpus.tables import table_rows

ROOT = Path(__file__).resolve().parents[3]
SOURCES = ROOT / "data" / "sources.toml"
RAW = ROOT / "data" / "raw"
CONVERTED = ROOT / "data" / "converted"
DOWNLOAD_TIMEOUT_S = 60.0


class HashMismatchError(Exception):
    pass


def fetch(source: Source, raw_dir: Path, client: httpx.Client) -> Path:
    """Download unless a verified copy is already there; refuse a file whose hash differs."""
    target = raw_dir / f"{source.id}.pdf"
    if target.exists() and _sha256(target.read_bytes()) == source.sha256:
        return target
    resp = client.get(source.url)
    _ = resp.raise_for_status()
    digest = _sha256(resp.content)
    if digest != source.sha256:
        raise HashMismatchError(f"{source.id}: expected sha256 {source.sha256}, got {digest}")
    raw_dir.mkdir(parents=True, exist_ok=True)
    target.write_bytes(resp.content)
    return target


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def convert(raw_dir: Path, out_dir: Path) -> None:
    """Docling CLI over the whole folder: one model load for every document."""
    out_dir.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-m", "docling.cli.main", "convert", str(raw_dir),
        "--no-ocr", "--image-export-mode", "placeholder",
        "--to", "md", "--to", "json", "--output", str(out_dir),
    ]  # fmt: skip
    # The arguments are our own paths and fixed flags, not user input.
    _ = subprocess.run(command, check=True)  # noqa: S603


def page_texts(
    docling_doc: dict[str, object], skipped_table_pages: tuple[int, ...] = ()
) -> dict[int, str]:
    """The text of each page, in document order, then its table rows, from Docling's JSON export."""
    pages: dict[int, list[str]] = {}
    texts = cast(list[dict[str, object]], docling_doc.get("texts", []))
    for item in texts:
        text = cast(str, item.get("text", ""))
        for prov in cast(list[dict[str, object]], item.get("prov", [])):
            pages.setdefault(cast(int, prov["page_no"]), []).append(text)
    for table in cast(list[dict[str, object]], docling_doc.get("tables", [])):
        if page_of(table) not in skipped_table_pages:
            pages.setdefault(page_of(table), []).extend(table_rows(table))
    return {page: "\n".join(parts) for page, parts in sorted(pages.items())}


def write_pages(out_dir: Path, source: Source) -> Path:
    """The text of each page as JSON; a conversion that lost or added a page is refused."""
    text = (out_dir / f"{source.id}.json").read_text(encoding="utf-8")
    docling_doc = cast(dict[str, object], json.loads(text))
    converted = len(cast(dict[str, object], docling_doc["pages"]))
    if converted != source.pages:
        raise ValueError(f"{source.id}: {converted} pages converted, the source has {source.pages}")
    target = out_dir / f"{source.id}.pages.json"
    texts = page_texts(docling_doc, source.skipped_table_pages)
    pages = {str(page): text for page, text in texts.items()}
    target.write_text(json.dumps(pages, ensure_ascii=False, indent=1), encoding="utf-8")
    return target


def main() -> int:
    sources = load_sources(SOURCES)
    with httpx.Client(timeout=DOWNLOAD_TIMEOUT_S, follow_redirects=True) as client:
        for source in sources:
            path = fetch(source, RAW, client)
            print(f"{source.id}: {path.name} sha256 ok")
    convert(RAW, CONVERTED)
    for source in sources:
        pages = write_pages(CONVERTED, source)
        print(f"{source.id}: {pages.name}")
    return 0
