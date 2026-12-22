"""Download refuses a changed file; page texts keep every text item on its page."""

import hashlib
from pathlib import Path

import httpx
import pytest

from konsultant_ai.corpus.build import HashMismatchError, fetch, page_texts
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


def client_serving(body: bytes, calls: list[str]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(200, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_download_with_the_pinned_hash_is_saved(tmp_path: Path) -> None:
    calls: list[str] = []

    path = fetch(source(hashlib.sha256(PDF).hexdigest()), tmp_path, client_serving(PDF, calls))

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
