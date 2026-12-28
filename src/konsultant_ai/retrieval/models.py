"""The embedding models M2 compares: exact revision, the prefixes each was trained with, tokenizer.

The prefixes are from the model cards. Without its own prefix a model still answers, only worse, so
only `tests/unit/test_models.py` notices one that is missing. All three models return 1024 numbers
per text and read at least 512 tokens, more than a chunk with its prefix.
"""

import importlib
from dataclasses import dataclass
from functools import cache
from typing import Protocol, cast

from tokenizers import Tokenizer

from konsultant_ai.retrieval.chunking import CountTokens
from konsultant_ai.retrieval.vectors import Encode

BATCH_SIZE = 16
# Half precision: similarity 1.0000 to the float32 vectors of the same texts (measured 2026-12-25).
DTYPE = "float16"


@dataclass(frozen=True, slots=True)
class EmbeddingModel:
    name: str
    revision: str
    query_prefix: str = ""
    passage_prefix: str = ""


# https://huggingface.co/intfloat/multilingual-e5-large (MIT)
E5_LARGE = EmbeddingModel(
    name="intfloat/multilingual-e5-large",
    revision="3d7cfbdacd47fdda877c5cd8a79fbcc4f2a574f3",
    query_prefix="query: ",
    passage_prefix="passage: ",
)
# https://huggingface.co/BAAI/bge-m3 (MIT): no prefix
BGE_M3 = EmbeddingModel(
    name="BAAI/bge-m3",
    revision="5617a9f61b028005a4858fdac845db406aefb181",
)
# https://huggingface.co/Qwen/Qwen3-Embedding-0.6B (Apache-2.0): an instruction on the query only
QWEN3 = EmbeddingModel(
    name="Qwen/Qwen3-Embedding-0.6B",
    revision="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
    query_prefix=(
        "Instruct: Given a customer question about car insurance, "
        "retrieve the policy terms that answer it\nQuery:"
    ),
)
MODELS = (E5_LARGE, BGE_M3, QWEN3)


def vector_file(model: EmbeddingModel) -> str:
    """The name says everything that changes a vector besides its text."""
    return f"{model.name.replace('/', '--')}-{model.revision[:8]}-{DTYPE}.sqlite"


def token_counter() -> CountTokens:
    """Counts with the tokenizer of e5-large, the model that reads the least (512 tokens)."""
    tokenizer = Tokenizer.from_pretrained(E5_LARGE.name, revision=E5_LARGE.revision)
    tokenizer.no_truncation()

    @cache
    def count(text: str) -> int:
        return len(tokenizer.encode(text, add_special_tokens=False).ids)

    return count


class _Vectors(Protocol):
    def tolist(self) -> list[list[float]]: ...


class _SentenceTransformer(Protocol):
    def encode(self, sentences: list[str], *, batch_size: int) -> _Vectors: ...


class _Library(Protocol):
    def SentenceTransformer(
        self, name: str, *, revision: str, model_kwargs: dict[str, str]
    ) -> _SentenceTransformer: ...


def encoder(model: EmbeddingModel) -> Encode:
    """Runs the model on this machine; it loads on the first call, so a cached run needs no GPU.

    sentence-transformers is imported by name: it is in the `embeddings` dependency group, which CI
    does not install, because it brings 18 CUDA packages on Linux.
    """

    @cache
    def load() -> _SentenceTransformer:
        library = cast(_Library, cast(object, importlib.import_module("sentence_transformers")))
        return library.SentenceTransformer(
            model.name, revision=model.revision, model_kwargs={"dtype": DTYPE}
        )

    def encode(texts: list[str]) -> list[list[float]]:
        return load().encode(texts, batch_size=BATCH_SIZE).tolist()

    return encode
