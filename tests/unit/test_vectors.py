"""Vectors are computed once per text, survive a restart, and rank by similarity."""

from array import array
from pathlib import Path

import pytest

from konsultant_ai.retrieval import vectors as module
from konsultant_ai.retrieval.vectors import VectorStore, nearest


class FakeModel:
    """A vector that depends only on the text; remembers what it was asked to encode."""

    def __init__(self) -> None:
        self.asked: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.asked.append(texts)
        return [[float(len(text)), 0.5] for text in texts]


def test_vectors_come_back_in_the_order_of_the_texts(tmp_path: Path) -> None:
    with VectorStore(tmp_path / "m.sqlite", FakeModel()) as store:
        assert [v.tolist() for v in store.vectors(["aaa", "b", "aaa"])] == [
            [3.0, 0.5],
            [1.0, 0.5],
            [3.0, 0.5],
        ]


def test_a_saved_text_does_not_go_through_the_model_again(tmp_path: Path) -> None:
    with VectorStore(tmp_path / "m.sqlite", FakeModel()) as store:
        store.vectors(["aaa", "b"])

    model = FakeModel()
    with VectorStore(tmp_path / "m.sqlite", model) as store:
        saved = store.vectors(["b", "cc", "aaa"])

    assert model.asked == [["cc"]]
    assert [v.tolist()[0] for v in saved] == [1.0, 2.0, 3.0]


def test_an_interrupted_run_keeps_the_batches_it_finished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "SAVE_EVERY", 2)

    def crash_on_the_last(texts: list[str]) -> list[list[float]]:
        if "ccc" in texts:
            raise RuntimeError("out of memory")
        return FakeModel()(texts)

    with (
        VectorStore(tmp_path / "m.sqlite", crash_on_the_last) as store,
        pytest.raises(RuntimeError, match="out of memory"),
    ):
        store.vectors(["a", "bb", "ccc"])

    model = FakeModel()
    with VectorStore(tmp_path / "m.sqlite", model) as store:
        store.vectors(["a", "bb", "ccc"])
    assert model.asked == [["ccc"]]


def test_nearest_puts_the_most_similar_vector_first() -> None:
    query = array("f", [1.0, 0.0])
    candidates = [array("f", [0.0, 1.0]), array("f", [1.0, 0.0]), array("f", [0.6, 0.8])]
    assert nearest(query, candidates) == [1, 2, 0]
