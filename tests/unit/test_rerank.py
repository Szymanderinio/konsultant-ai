"""The order after the reranker, and what the reranker reads. The model is a fake: CI has no GPU."""

import re
import sys
from types import SimpleNamespace

import pytest

from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.rerank import BGE, QWEN3, RERANKERS, reranker, top

PLUS = Chunk("uniqa-assistance", "Auto zastępcze na 4 dni.", "WARIANT PLUS")
VIP = Chunk("uniqa-assistance", "Auto zastępcze na 15 dni.", "WARIANT VIP")
THEFT = Chunk("pzu-auto", "Kradzież zgłoś policji.")
QUESTION = "Mam VIP. Na ile dni dostanę auto?"


def test_the_best_points_come_first_and_only_the_first_few_stay() -> None:
    def points(question: str, texts: list[str]) -> list[float]:
        assert question == QUESTION
        return [0.9 if "15 dni" in text else 0.2 if "4 dni" in text else 0.1 for text in texts]

    assert top(QUESTION, [PLUS, THEFT, VIP], points, 2) == [VIP, PLUS]


def test_the_reranker_reads_the_variant_in_front_of_the_text() -> None:
    read: list[str] = []

    def points(_question: str, texts: list[str]) -> list[float]:
        read.extend(texts)
        return [0.0] * len(texts)

    top(QUESTION, [VIP, THEFT], points, 5)
    assert read == ["WARIANT VIP Auto zastępcze na 15 dni.", "Kradzież zgłoś policji."]


def test_equal_points_keep_the_order_of_the_search() -> None:
    found = [THEFT, VIP, PLUS]
    assert top(QUESTION, found, lambda _question, texts: [0.5] * len(texts), 5) == found


def test_nothing_found_asks_no_model() -> None:
    def points(_question: str, _texts: list[str]) -> list[float]:
        raise AssertionError("asked about no texts")

    assert top(QUESTION, [], points, 5) == []


def test_each_missing_point_is_an_error_not_a_lost_chunk() -> None:
    with pytest.raises(ValueError, match="longer"):
        top(QUESTION, [PLUS, VIP], lambda _question, _texts: [0.5], 5)


def test_every_reranker_is_pinned_to_a_commit() -> None:
    assert all(re.fullmatch(r"[0-9a-f]{40}", model.revision) for model in RERANKERS)


def test_the_library_loads_the_pinned_model_once_and_gets_question_and_text_in_this_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loaded: list[object] = []

    class FakeCrossEncoder:
        def __init__(
            self,
            name: str,
            *,
            revision: str,
            model_kwargs: dict[str, str],
            prompts: dict[str, str] | None,
            default_prompt_name: str | None,
        ) -> None:
            loaded.append((name, revision, model_kwargs, prompts, default_prompt_name))

        def predict(self, pairs: list[tuple[str, str]], *, batch_size: int) -> SimpleNamespace:
            assert batch_size > 0
            assert pairs == [("pytanie", "a"), ("pytanie", "bc")]
            return SimpleNamespace(tolist=lambda: [float(len(text)) for _, text in pairs])

    library = SimpleNamespace(CrossEncoder=FakeCrossEncoder)
    monkeypatch.setitem(sys.modules, "sentence_transformers", library)

    points = reranker(BGE)
    assert loaded == []
    assert points("pytanie", ["a", "bc"]) == [1.0, 2.0]
    points("pytanie", ["a", "bc"])
    dtype = {"dtype": "float16"}
    assert loaded == [("BAAI/bge-reranker-v2-m3", BGE.revision, dtype, None, None)]

    # Qwen3 is a language model: it is told what to look for, in the form its card gives.
    reranker(QWEN3)("pytanie", ["a", "bc"])
    assert loaded[1:] == [
        ("Qwen/Qwen3-Reranker-0.6B", QWEN3.revision, dtype, {"task": QWEN3.task}, "task")
    ]
