"""The words of a text for BM25: dictionary forms from spaCy, and "§ 13" as one word."""

import hashlib
import importlib
import io
import zipfile
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from konsultant_ai.retrieval import lemmas as module
from konsultant_ai.retrieval.lemmas import (
    MODEL_FOLDER,
    MODEL_URL,
    ModelHashError,
    download,
    lemmatizer,
    search_words,
)

FORMS = {"kluczyków": "kluczyk", "kluczyki": "kluczyk", "umowie": "umowa"}


def lemmatize(texts: list[str]) -> list[list[str]]:
    return [[FORMS.get(word, word) for word in text.split()] for text in texts]


def test_two_forms_of_a_word_become_the_same_word() -> None:
    assert search_words(["zgubione kluczyki", "brak kluczyków"], lemmatize) == [
        ["zgubione", "kluczyk"],
        ["brak", "kluczyk"],
    ]


@pytest.mark.parametrize(
    ("text", "reference"),
    [("§ 13", "§13"), ("§13", "§13"), ("art. 33", "art33"), ("Art. 14a", "art14a")],
)
def test_a_paragraph_and_its_number_are_one_word(text: str, reference: str) -> None:
    # With "13" alone every "13 dni" and "ust. 13" is a hit too.
    assert reference in search_words([f"zgodnie z {text} umowy"], lemmatize)[0]


def test_other_numbers_and_words_ending_in_art_are_not_references() -> None:
    (words,) = search_words(["start 13 dni po ust. 4"], lemmatize)

    assert words == ["start", "13", "dni", "po", "ust", "4"]


def wheel() -> bytes:
    """The archive as published: the model is in a folder inside the package."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr(f"pl_core_news_sm/{MODEL_FOLDER}/meta.json", "{}")
        archive.writestr(f"pl_core_news_sm/{MODEL_FOLDER}/LICENSE", "GPL")
        archive.writestr("pl_core_news_sm/__init__.py", "raise SystemExit")
    return packed.getvalue()


def serving(body: bytes) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == MODEL_URL
        return httpx.Response(200, content=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_the_model_is_unpacked_with_its_license(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "MODEL_SHA256", hashlib.sha256(wheel()).hexdigest())

    folder = download(tmp_path, serving(wheel()))

    assert folder == tmp_path / MODEL_FOLDER
    assert sorted(path.name for path in folder.iterdir()) == ["LICENSE", "meta.json"]
    assert [path.name for path in tmp_path.iterdir()] == [MODEL_FOLDER]


def test_a_changed_model_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    with pytest.raises(ModelHashError, match="expected sha256"):
        download(tmp_path, serving(wheel()))

    assert list(tmp_path.iterdir()) == []


def test_a_missing_model_says_how_to_get_it(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="run `make lemma-model`"):
        lemmatizer(tmp_path)


def test_spacy_loads_the_downloaded_folder_without_the_parts_that_only_cost_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / MODEL_FOLDER).mkdir()
    loaded: list[tuple[Path, list[str]]] = []

    def token(lemma: str, *, punct: bool = False, space: bool = False) -> SimpleNamespace:
        return SimpleNamespace(lemma_=lemma, is_punct=punct, is_space=space)

    class Pipeline:
        def pipe(self, texts: list[str]) -> list[list[SimpleNamespace]]:
            ending = [token(".", punct=True), token("\n", space=True)]
            return [[token("Kluczyk"), *ending] for _ in texts]

    def load(path: Path, *, disable: list[str]) -> Pipeline:
        loaded.append((path, disable))
        return Pipeline()

    def library(name: str) -> SimpleNamespace:
        assert name == "spacy"
        return SimpleNamespace(load=load)

    monkeypatch.setattr(importlib, "import_module", library)

    lemmatize_texts = lemmatizer(tmp_path)

    assert lemmatize_texts(["Kluczyki.", "Kluczyk"]) == [["kluczyk"], ["kluczyk"]]
    assert loaded == [(tmp_path / MODEL_FOLDER, ["parser", "ner"])]
