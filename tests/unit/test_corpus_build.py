"""Download refuses a changed file; page texts keep every text item on its page."""

import hashlib
import json
import subprocess
from pathlib import Path

import httpx
import pytest

from konsultant_ai.corpus.build import HashMismatchError, convert, fetch, page_texts, write_pages
from konsultant_ai.corpus.sources import Source

PDF = b"%PDF-1.7 the terms"


def source(sha: str) -> Source:
    return Source(
        id="allianz-ac",
        scope="ac",
        publisher="Allianz",
        title="OWU",
        url="https://example.com/owu.pdf",
        sha256=sha,
        pages=1,
    )


def one_cell_table(text: str, page: int) -> dict[str, object]:
    cell = {"text": text, "column_header": False, "row_section": False, "start_col_offset_idx": 0}
    return {"data": {"grid": [[cell]]}, "prov": [{"page_no": page}]}


def client_serving(body: bytes, calls: list[str], status: int = 200) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(status, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_download_with_the_pinned_hash_is_saved(tmp_path: Path) -> None:
    calls: list[str] = []

    raw = tmp_path / "data" / "raw"  # a fresh clone has neither folder

    path = fetch(source(hashlib.sha256(PDF).hexdigest()), raw, client_serving(PDF, calls))

    assert path.read_bytes() == PDF
    assert calls == ["https://example.com/owu.pdf"]


def test_a_changed_document_is_refused_and_not_saved(tmp_path: Path) -> None:
    with pytest.raises(HashMismatchError, match="allianz-ac: expected sha256"):
        fetch(source(hashlib.sha256(PDF).hexdigest()), tmp_path, client_serving(b"other", []))

    assert not (tmp_path / "allianz-ac.pdf").exists()


def test_a_verified_copy_is_not_downloaded_again(tmp_path: Path) -> None:
    (tmp_path / "allianz-ac.pdf").write_bytes(PDF)
    calls: list[str] = []

    fetch(source(hashlib.sha256(PDF).hexdigest()), tmp_path, client_serving(PDF, calls))

    assert calls == []


def test_a_damaged_copy_on_disk_is_downloaded_again(tmp_path: Path) -> None:
    (tmp_path / "allianz-ac.pdf").write_bytes(b"half a file")

    path = fetch(source(hashlib.sha256(PDF).hexdigest()), tmp_path, client_serving(PDF, []))

    assert path.read_bytes() == PDF


def test_a_failed_download_says_what_the_server_answered(tmp_path: Path) -> None:
    # Without the status it would look like the publisher changed the document.
    with pytest.raises(httpx.HTTPStatusError, match="503"):
        fetch(source("0" * 64), tmp_path, client_serving(b"busy", [], status=503))


def test_docling_runs_without_ocr_and_a_failure_stops_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[list[str], bool]] = []

    def run(command: list[str], *, check: bool) -> None:
        calls.append((command, check))

    monkeypatch.setattr(subprocess, "run", run)

    convert(tmp_path / "raw", tmp_path / "converted")

    ((command, check),) = calls
    assert "--no-ocr" in command
    assert command[command.index("--output") + 1] == str(tmp_path / "converted")
    assert {command[n + 1] for n, part in enumerate(command) if part == "--to"} == {"md", "json"}
    assert check


def converted(folder: Path, pages: int) -> None:
    doc: dict[str, object] = {
        "pages": {str(n): {} for n in range(1, pages + 1)},
        "texts": [{"text": "§ 1. Szkoda całkowita", "prov": [{"page_no": 1}]}],
    }
    (folder / "allianz-ac.json").write_text(json.dumps(doc))


def test_the_text_of_each_page_is_written_for_the_quote_check(tmp_path: Path) -> None:
    converted(tmp_path, pages=1)

    path = write_pages(tmp_path, source("0" * 64))

    assert json.loads(path.read_text(encoding="utf-8")) == {"1": "§ 1. Szkoda całkowita"}


def test_a_conversion_with_a_missing_page_is_refused(tmp_path: Path) -> None:
    converted(tmp_path, pages=2)

    with pytest.raises(ValueError, match="allianz-ac: 2 pages converted, the source has 1"):
        write_pages(tmp_path, source("0" * 64))


def test_a_skipped_table_is_not_in_the_written_pages(tmp_path: Path) -> None:
    converted(tmp_path, pages=1)
    path = tmp_path / "allianz-ac.json"
    doc = {**json.loads(path.read_text()), "tables": [one_cell_table("Standard: 650 km", 1)]}
    path.write_text(json.dumps(doc))

    kept = write_pages(tmp_path, source("0" * 64)).read_text(encoding="utf-8")
    without = source("0" * 64).model_copy(update={"skipped_table_pages": (1,)})
    skipped = write_pages(tmp_path, without)

    assert "650 km" in kept
    assert "650 km" not in skipped.read_text(encoding="utf-8")


def test_page_texts_put_each_text_item_on_its_page_in_order() -> None:
    doc: dict[str, object] = {
        "texts": [
            {"text": "§ 1. Definicje", "prov": [{"page_no": 1}]},
            {"text": "Szkoda parkingowa", "prov": [{"page_no": 2}]},
            {"text": "ciąg dalszy", "prov": [{"page_no": 2}, {"page_no": 3}]},
            {"text": "stopka bez strony", "prov": []},
        ]
    }

    assert page_texts(doc) == {
        1: "§ 1. Definicje",
        2: "Szkoda parkingowa\nciąg dalszy",
        3: "ciąg dalszy",
    }


def test_page_texts_have_the_table_rows_but_not_the_skipped_ones() -> None:
    # A quote from a table is checked against its page; a skipped table must not confirm one.
    doc: dict[str, object] = {
        "texts": [{"text": "§ 9. Odszkodowanie", "prov": [{"page_no": 1}]}],
        "tables": [one_cell_table("do 3 lat: 25%", 1), one_cell_table("Standard: 650 km", 2)],
    }

    assert page_texts(doc, skipped_table_pages=(2,)) == {1: "§ 9. Odszkodowanie\ndo 3 lat: 25%"}
