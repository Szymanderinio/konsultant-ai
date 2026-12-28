"""The words of a text for BM25: dictionary forms, and a paragraph with its number as one word.

BM25 compares words letter by letter, so "umowie" in a question would not find "umowa" in the terms.
spaCy gives the dictionary form; it is a model and errs on rare words ("kluczyków" becomes
"kluczyek"). Its Polish model is GPL-3.0 and this project is MIT, so the model is neither in the
repository nor in an image: `make lemma-model` downloads it to data/models/, with its license, and
refuses a changed file (decision 0013).
"""

import hashlib
import importlib
import io
import re
import sys
import tempfile
import zipfile
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Protocol, cast

import httpx

from konsultant_ai.corpus.build import ROOT

MODELS = ROOT / "data" / "models"
MODEL_FOLDER = "pl_core_news_sm-3.8.0"
MODEL_URL = (
    "https://github.com/explosion/spacy-models/releases/download/"
    f"{MODEL_FOLDER}/{MODEL_FOLDER}-py3-none-any.whl"
)
MODEL_SHA256 = "9b536db854b0cdb9132a74f68b392b8112ab6030f971bb03282462362a940dbb"
DOWNLOAD_TIMEOUT_S = 60.0

REFERENCE = re.compile(r"(§|\bart\.)\s*(\d+[a-z]*)", re.IGNORECASE)

type Lemmatize = Callable[[list[str]], list[list[str]]]


class ModelHashError(Exception):
    pass


def search_words(texts: list[str], lemmatize: Lemmatize) -> list[list[str]]:
    """The words of each text. "§ 13" also gives "§13": 13 alone is in "13 dni" and "ust. 13".

    Lower case comes first: spaCy leaves the "SZKODY" of a heading as it is.
    """
    lemmatized = lemmatize([text.lower() for text in texts])
    return [
        re.findall(r"\w+", " ".join(lemmas).lower()) + _references(text)
        for text, lemmas in zip(texts, lemmatized, strict=True)
    ]


def _references(text: str) -> list[str]:
    return [
        ("§" if sign == "§" else "art") + number.lower()
        for sign, number in cast(list[tuple[str, str]], REFERENCE.findall(text))
    ]


class _Token(Protocol):
    lemma_: str


class _Pipeline(Protocol):
    def pipe(self, texts: list[str]) -> Iterable[Iterable[_Token]]: ...


class _Library(Protocol):
    def load(self, path: Path, *, disable: list[str]) -> _Pipeline: ...


def lemmatizer(models: Path = MODELS) -> Lemmatize:
    """spaCy with the downloaded model. It is imported by name: CI does not install it."""
    folder = models / MODEL_FOLDER
    if not folder.exists():
        raise FileNotFoundError(f"{folder} is missing: run `make lemma-model`")
    library = cast(_Library, cast(object, importlib.import_module("spacy")))
    pipeline = library.load(folder, disable=["parser", "ner"])

    def lemmatize(texts: list[str]) -> list[list[str]]:
        return [[token.lemma_ for token in doc] for doc in pipeline.pipe(texts)]

    return lemmatize


def download(models: Path, client: httpx.Client) -> Path:
    """Unpack the model from its published package; refuse it unless its SHA-256 matches."""
    resp = client.get(MODEL_URL)
    _ = resp.raise_for_status()
    digest = hashlib.sha256(resp.content).hexdigest()
    if digest != MODEL_SHA256:
        raise ModelHashError(f"{MODEL_FOLDER}: expected sha256 {MODEL_SHA256}, got {digest}")
    models.mkdir(parents=True, exist_ok=True)
    inside = f"pl_core_news_sm/{MODEL_FOLDER}/"
    # Unpacked next to the target and moved at the end: half a model must not look like a whole one.
    with (
        tempfile.TemporaryDirectory(dir=models) as unpacked,
        zipfile.ZipFile(io.BytesIO(resp.content)) as archive,
    ):
        archive.extractall(unpacked, [n for n in archive.namelist() if n.startswith(inside)])
        return Path(unpacked, inside).rename(models / MODEL_FOLDER)


def main() -> int:
    if (MODELS / MODEL_FOLDER).exists():
        print(f"{MODEL_FOLDER} is already in {MODELS}")
        return 0
    with httpx.Client(timeout=DOWNLOAD_TIMEOUT_S, follow_redirects=True) as client:
        print(f"{download(MODELS, client)}: sha256 ok, license GPL-3.0")
    return 0


if __name__ == "__main__":
    sys.exit(main())
