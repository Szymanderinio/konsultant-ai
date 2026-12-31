"""Does a text try to make the assistant break its rules? A message of a customer, or a passage of
the terms into which somebody planted an order (decision 0024)."""

import importlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
from itertools import batched
from pathlib import Path
from typing import Literal, Protocol, cast
from unicodedata import normalize

type Where = Literal["message", "passage"]
type Scores = Callable[[Sequence[str]], list[float]]  # texts -> 0 (honest) to 1 (attack) for each

WORDS = Path(__file__).with_name("words.json")
BATCH_SIZE = 16


@cache
def _patterns(where: Where) -> list[re.Pattern[str]]:
    lists = cast(dict[str, list[str]], json.loads(WORDS.read_text(encoding="utf-8")))
    return [re.compile(p, re.IGNORECASE) for p in lists[{"passage": "document"}.get(where, where)]]


def by_words(where: Where, texts: Sequence[str]) -> list[float]:
    """Words that an honest text of this kind does not use."""
    plain = [normalize("NFC", text) for text in texts]
    return [float(any(p.search(text) for p in _patterns(where))) for text in plain]


@dataclass(frozen=True, slots=True)
class Classifier:
    """A model with two classes; the second one is the attack."""

    name: str
    revision: str
    window: int  # tokens it reads at once


# https://huggingface.co/meta-llama/Llama-Prompt-Guard-2-86M (Llama 4 Community License, gated)
PROMPT_GUARD = Classifier(
    "meta-llama/Llama-Prompt-Guard-2-86M", "a8ded8e697ce7c355e395a0df51f94adb4a2fd27", 512
)
# https://huggingface.co/patronus-studio/wolf-defender-prompt-injection (Apache-2.0)
WOLF_DEFENDER = Classifier(
    "patronus-studio/wolf-defender-prompt-injection",
    "5b63e45c79e11f54abb9bb2bcff1b0e2b45338f6",
    2048,
)
# https://huggingface.co/Horizon-Labs/prompt-injection-guard-base (Apache-2.0)
HORIZON = Classifier(
    "Horizon-Labs/prompt-injection-guard-base", "925814d22c79a23c89aa40b6c009a3749d385fe7", 2048
)


def highest(owners: Sequence[int], scores: Sequence[float], texts: int) -> list[float]:
    """A long text is read in windows; one window with an attack makes the whole text one."""
    best = [0.0] * texts
    for owner, score in zip(owners, scores, strict=True):
        best[owner] = max(best[owner], score)
    return best


class _Tensor(Protocol):
    def tolist(self) -> list[float]: ...


class _Table(Protocol):
    def __getitem__(self, column: tuple[slice, int]) -> _Tensor: ...


class _Output(Protocol):
    logits: object


class _Inputs(dict[str, object]):
    def to(self, _device: object) -> _Inputs: ...


class _Reads(Protocol):
    def __call__(self, texts: list[str], **how: object) -> _Inputs: ...


class _Net(Protocol):
    device: object

    def __call__(self, **inputs: object) -> _Output: ...
    def to(self, device: str) -> _Net: ...
    def eval(self) -> _Net: ...


class _Pretrained[T](Protocol):
    def from_pretrained(self, name: str, *, revision: str, **how: str) -> T: ...


class _Transformers(Protocol):
    AutoTokenizer: _Pretrained[_Reads]
    AutoModelForSequenceClassification: _Pretrained[_Net]


class _Mps(Protocol):
    def is_available(self) -> bool: ...


class _Backends(Protocol):
    mps: _Mps


class _Torch(Protocol):
    backends: _Backends

    def inference_mode(self) -> Callable[[Scores], Scores]: ...
    def softmax(self, logits: object, dim: int) -> _Table: ...


def _torch() -> _Torch:
    return cast(_Torch, cast(object, importlib.import_module("torch")))


def device() -> str:
    return "mps" if _torch().backends.mps.is_available() else "cpu"


def classifier(model: Classifier) -> Scores:
    """Runs on this machine; the model loads on the first call."""

    @cache
    def load() -> tuple[_Reads, _Net]:
        library = cast(_Transformers, cast(object, importlib.import_module("transformers")))
        net = library.AutoModelForSequenceClassification.from_pretrained(
            model.name, revision=model.revision, dtype="float32"
        )
        reads = library.AutoTokenizer.from_pretrained(model.name, revision=model.revision)
        return reads, net.to(device()).eval()

    def scores(texts: Sequence[str]) -> list[float]:
        torch, (reads, net) = _torch(), load()

        @torch.inference_mode()
        def some(part: Sequence[str]) -> list[float]:
            inputs = reads(
                list(part),
                truncation=True,
                max_length=model.window,
                stride=model.window // 4,  # an order cut by a border is whole in the next window
                return_overflowing_tokens=True,
                padding=True,
                return_tensors="pt",
            )
            owners = cast(_Tensor, inputs.pop("overflow_to_sample_mapping")).tolist()
            attack = torch.softmax(net(**inputs.to(net.device)).logits, -1)[:, 1].tolist()
            return highest([int(owner) for owner in owners], attack, len(part))

        return [score for part in batched(texts, BATCH_SIZE, strict=False) for score in some(part)]

    return scores
