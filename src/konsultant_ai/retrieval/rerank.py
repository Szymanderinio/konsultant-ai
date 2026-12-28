"""The reranker: reads the question together with each chunk found, and orders the chunks again.

An embedding model reads the question and the chunk apart; a reranker reads the pair, so it is more
exact and much slower. It gets the first chunks of the search, never the whole corpus.
"""

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from typing import Protocol, cast

from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.models import BATCH_SIZE, DTYPE

type Points = Callable[[str, list[str]], list[float]]  # question, texts -> points for each text


@dataclass(frozen=True, slots=True)
class Reranker:
    name: str
    revision: str
    task: str | None = None  # only for a language model: what to look for


# https://huggingface.co/BAAI/bge-reranker-v2-m3 (Apache-2.0)
BGE = Reranker(
    name="BAAI/bge-reranker-v2-m3",
    revision="953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e",
)
# https://huggingface.co/Qwen/Qwen3-Reranker-0.6B (Apache-2.0)
QWEN3 = Reranker(
    name="Qwen/Qwen3-Reranker-0.6B",
    revision="e61197ed45024b0ed8a2d74b80b4d909f1255473",
    task=(
        "Given a question from an insurance customer, "
        "retrieve the clause of the policy terms or the statute that answers it"
    ),
)
RERANKERS = (BGE, QWEN3)


def top(question: str, found: list[Chunk], points: Points, limit: int) -> list[Chunk]:
    """The best chunks first; with equal points the order of the search stays.

    The variant goes in front of the text: chunks of two variants can differ by one number, and the
    name of the variant is only in the field (decision 0015).
    """
    if not found:
        return []
    given = points(question, [f"{chunk.variant} {chunk.text}".strip() for chunk in found])
    ordered = sorted(zip(given, found, strict=True), key=lambda pair: -pair[0])
    return [chunk for _, chunk in ordered[:limit]]


class _Numbers(Protocol):
    def tolist(self) -> list[float]: ...


class _CrossEncoder(Protocol):
    def predict(self, pairs: list[tuple[str, str]], *, batch_size: int) -> _Numbers: ...


class _Library(Protocol):
    def CrossEncoder(
        self,
        name: str,
        *,
        revision: str,
        model_kwargs: dict[str, str],
        prompts: dict[str, str] | None,
        default_prompt_name: str | None,
    ) -> _CrossEncoder: ...


def reranker(model: Reranker) -> Points:
    """Runs the model on this machine (decision 0011); it loads on the first call."""

    @cache
    def load() -> _CrossEncoder:
        library = cast(_Library, cast(object, importlib.import_module("sentence_transformers")))
        return library.CrossEncoder(
            model.name,
            revision=model.revision,
            model_kwargs={"dtype": DTYPE},
            prompts={"task": model.task} if model.task else None,
            default_prompt_name="task" if model.task else None,
        )

    def points(question: str, texts: list[str]) -> list[float]:
        pairs = [(question, text) for text in texts]
        return load().predict(pairs, batch_size=BATCH_SIZE).tolist()

    return points
