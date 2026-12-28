"""The embedding models M2 compares: exact revision, the prefixes each was trained with, tokenizer.

The prefixes are from the model cards. Without its own prefix a model still answers, only worse, so
only `tests/unit/test_models.py` notices one that is missing. All three models return 1024 numbers
per text and read at least 512 tokens, more than a chunk with its prefix.
"""

import importlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache
from math import sumprod
from typing import Literal, Protocol, cast, overload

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
SPARSE_LAYER = "sparse_linear.pt"  # in the repository of bge-m3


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


type TokenWeights = dict[int, float]  # the number of a token -> its weight
type EncodeBoth = Callable[[list[str]], list[tuple[list[float], TokenWeights]]]


class _Tensor[T](Protocol):
    def tolist(self) -> T: ...


# What one pass leaves behind for a text; "input_ids" are the numbers of its tokens.
class _Pass(Protocol):
    @overload
    def __getitem__(self, key: Literal["input_ids"], /) -> _Tensor[list[int]]: ...
    @overload
    def __getitem__(self, key: Literal["sentence_embedding"], /) -> _Tensor[list[float]]: ...
    @overload
    def __getitem__(self, key: Literal["token_embeddings"], /) -> _Tensor[list[list[float]]]: ...


class _Tokenizer(Protocol):
    all_special_ids: list[int]


class _SentenceTransformer(Protocol):
    tokenizer: _Tokenizer

    @overload
    def encode(self, sentences: list[str], *, batch_size: int) -> _Tensor[list[list[float]]]: ...
    @overload
    def encode(
        self, sentences: list[str], *, batch_size: int, output_value: None
    ) -> list[_Pass]: ...


class _Library(Protocol):
    def SentenceTransformer(
        self, name: str, *, revision: str, model_kwargs: dict[str, str]
    ) -> _SentenceTransformer: ...


class _Hub(Protocol):
    def hf_hub_download(self, name: str, file: str, *, revision: str) -> str: ...


class _Torch(Protocol):
    def load(self, path: str, *, weights_only: bool) -> dict[str, _Tensor[list[object]]]: ...


def _load(model: EmbeddingModel) -> _SentenceTransformer:
    """sentence-transformers is imported by name: it is in the `embeddings` dependency group, which
    CI does not install, because it brings 18 CUDA packages on Linux."""
    library = cast(_Library, cast(object, importlib.import_module("sentence_transformers")))
    return library.SentenceTransformer(
        model.name, revision=model.revision, model_kwargs={"dtype": DTYPE}
    )


def encoder(model: EmbeddingModel) -> Encode:
    """Runs the model on this machine; it loads on the first call, so a cached run needs no GPU."""

    @cache
    def load() -> _SentenceTransformer:
        return _load(model)

    def encode(texts: list[str]) -> list[list[float]]:
        return load().encode(texts, batch_size=BATCH_SIZE).tolist()

    return encode


def encoder_with_token_weights() -> EncodeBoth:
    """One pass of bge-m3: the vector of each text, and a weight for every token in it.

    The weight comes from a small layer that the authors publish beside the model and
    sentence-transformers does not read (decision 0016).
    """

    @cache
    def load() -> tuple[_SentenceTransformer, list[float], float]:
        hub = cast(_Hub, cast(object, importlib.import_module("huggingface_hub")))
        torch = cast(_Torch, cast(object, importlib.import_module("torch")))
        path = hub.hf_hub_download(BGE_M3.name, SPARSE_LAYER, revision=BGE_M3.revision)
        layer = torch.load(path, weights_only=True)
        [weight] = cast(list[list[float]], layer["weight"].tolist())
        [bias] = cast(list[float], layer["bias"].tolist())
        return _load(BGE_M3), weight, bias

    def encode(texts: list[str]) -> list[tuple[list[float], TokenWeights]]:
        model, weight, bias = load()
        marks = set(model.tokenizer.all_special_ids)
        return [
            (
                row["sentence_embedding"].tolist(),
                _highest(
                    (token, sumprod(state, weight) + bias)
                    for token, state in zip(
                        row["input_ids"].tolist(), row["token_embeddings"].tolist(), strict=True
                    )
                    if token not in marks
                ),
            )
            for row in model.encode(texts, batch_size=BATCH_SIZE, output_value=None)
        ]

    return encode


def _highest(weights: Iterable[tuple[int, float]]) -> TokenWeights:
    """A token that occurs twice keeps the higher weight; one that is not above zero has none."""
    best: TokenWeights = {}
    for token, weight in weights:
        if weight > best.get(token, 0.0):
            best[token] = weight
    return best
