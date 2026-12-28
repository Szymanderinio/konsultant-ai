"""What reaches the embedding library: a wrong prefix, revision or precision changes every result
and fails nothing else."""

import re
import sys
from types import SimpleNamespace

import pytest

from konsultant_ai.retrieval import models as module
from konsultant_ai.retrieval.models import (
    BGE_M3,
    E5_LARGE,
    MODELS,
    QWEN3,
    encoder,
    token_counter,
    vector_file,
)


def test_each_model_gets_the_prefixes_from_its_model_card() -> None:
    assert (E5_LARGE.query_prefix, E5_LARGE.passage_prefix) == ("query: ", "passage: ")
    assert (BGE_M3.query_prefix, BGE_M3.passage_prefix) == ("", "")
    task, query = QWEN3.query_prefix.split("\n")
    assert task.startswith("Instruct: ")
    assert (query, QWEN3.passage_prefix) == ("Query:", "")


def test_vectors_of_another_model_revision_or_precision_go_to_another_file() -> None:
    assert vector_file(E5_LARGE) == "intfloat--multilingual-e5-large-3d7cfbda-float16.sqlite"
    assert len({vector_file(model) for model in MODELS}) == len(MODELS)


def test_every_model_is_pinned_to_a_commit() -> None:
    # A branch name would load whatever was pushed last, and the saved results would stop matching.
    assert all(re.fullmatch(r"[0-9a-f]{40}", model.revision) for model in MODELS)


def test_tokens_are_counted_whole_and_without_the_marks_the_model_adds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeTokenizer:
        truncates: bool = True

        def no_truncation(self) -> None:
            self.truncates = False

        def encode(self, text: str, *, add_special_tokens: bool) -> SimpleNamespace:
            ids = text.split()[: 3 if self.truncates else None]
            return SimpleNamespace(ids=["<s>", *ids, "</s>"] if add_special_tokens else ids)

    asked: list[tuple[str, str]] = []

    def from_pretrained(name: str, *, revision: str) -> FakeTokenizer:
        asked.append((name, revision))
        return FakeTokenizer()

    monkeypatch.setattr(module, "Tokenizer", SimpleNamespace(from_pretrained=from_pretrained))

    assert token_counter()("jeden dwa trzy cztery") == 4
    assert asked == [(E5_LARGE.name, E5_LARGE.revision)]


def test_the_library_loads_the_pinned_revision_once_and_only_when_needed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded: list[tuple[str, str, dict[str, str]]] = []

    class FakeTransformer:
        def __init__(self, name: str, *, revision: str, model_kwargs: dict[str, str]) -> None:
            loaded.append((name, revision, model_kwargs))

        def encode(self, sentences: list[str], *, batch_size: int) -> SimpleNamespace:
            assert batch_size > 0
            return SimpleNamespace(tolist=lambda: [[float(len(s))] for s in sentences])

    fake = SimpleNamespace(SentenceTransformer=FakeTransformer)
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake)

    encode = encoder(BGE_M3)
    assert loaded == []  # a run that finds every vector on disk needs no model

    assert encode(["ab", "c"]) == [[2.0], [1.0]]
    assert encode(["abc"]) == [[3.0]]
    assert loaded == [("BAAI/bge-m3", BGE_M3.revision, {"dtype": "float16"})]
