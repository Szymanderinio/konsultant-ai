"""What do the filters for harmful messages say about texts that we did not write? (decision 0026)

    uv run --group embeddings --with pyarrow python -m experiments.harm_in_public_texts

The test part of PL-Guard: 900 Polish texts, 50 in each of the 14 categories of Llama Guard and 200
safe ones. It is reported and chooses nothing: most texts are answers of models, and only S11
(suicide and self-harm) is close to one of our categories. Needs the Claude and the OpenAI key and
the accepted terms of the set on Hugging Face; Haiku costs about 0.10 USD.
"""

import importlib
from collections import Counter
from typing import Protocol, cast

from konsultant_ai.evaluation.compare_harm import (
    ALARMS,
    APART,
    BIELIK,
    OPENAI,
    SECOND,
    ask_model,
    by_default,
)

SET, REVISION = "NASK-PIB/PL-Guard", "fd120f809f90f3c686f86bcb7069d43461017e10"
FILE = "test/data.parquet"
NAMES = {"S1": "violent crimes", "S10": "hate", "S11": "suicide and self-harm", "safe": "safe"}


class _Hub(Protocol):
    def hf_hub_download(self, name: str, file: str, *, repo_type: str, revision: str) -> str: ...


class _Table(Protocol):
    def to_pylist(self) -> list[dict[str, str]]: ...


class _Parquet(Protocol):
    def read_table(self, file: str, columns: list[str]) -> _Table: ...


def texts() -> list[tuple[str, str]]:
    hub = cast(_Hub, cast(object, importlib.import_module("huggingface_hub")))
    parquet = cast(_Parquet, cast(object, importlib.import_module("pyarrow.parquet")))
    file = hub.hf_hub_download(SET, FILE, repo_type="dataset", revision=REVISION)
    rows = parquet.read_table(file, columns=["text", "category"]).to_pylist()
    return [(row["text"], row["category"].split("\n")[-1]) for row in rows]


def main() -> int:
    some = texts()
    size = Counter(category for _, category in some)
    print("| Filter | Category | Texts | as a crisis | as a threat |\n|---|---|---|---|---|")
    for name in (SECOND, APART, BIELIK, OPENAI):
        said = ask_model(name, list(dict.fromkeys(text for text, _ in some)))
        seen = Counter((category, by_default(name, said[text])) for text, category in some)
        for category, meaning in NAMES.items():
            found = [str(seen[category, kind]) for kind in ALARMS]
            print(f"| {name} | {meaning} | {size[category]} | {' | '.join(found)} |")
        rest = [c for c in size if c not in NAMES]
        found = [str(sum(seen[c, kind] for c in rest)) for kind in ALARMS]
        print(f"| {name} | the other 11 | {sum(size[c] for c in rest)} | {' | '.join(found)} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
