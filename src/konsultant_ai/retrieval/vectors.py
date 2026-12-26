"""Vectors of texts, kept on disk, and the search over them.

A model turns a text into a vector (a list of numbers) so that texts with a similar meaning get
similar vectors. Computing one takes the GPU, comparing two does not: vectors are saved, and a text
that two ways of cutting share is computed once.
"""

import sqlite3
from array import array
from collections.abc import Callable
from hashlib import sha256
from itertools import batched
from math import hypot, sumprod
from pathlib import Path
from types import TracebackType
from typing import Self, cast

type Vector = array[float]
type Encode = Callable[[list[str]], list[list[float]]]

SAVE_EVERY = 256  # an interrupted run loses at most this many vectors


class VectorStore:
    """One file per model: the same text has a different vector in each."""

    def __init__(self, path: Path, encode: Encode) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._encode: Encode = encode
        self._db: sqlite3.Connection = sqlite3.connect(path)
        self._db.execute("CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB)")

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._db.close()

    def vectors(self, texts: list[str]) -> list[Vector]:
        """One vector per text, in the same order; only the new texts go through the model.

        Every vector comes back with length 1. Models run in half precision return lengths of 0.9998
        to 1.0005, which is enough to swap two chunks that are almost equally similar.
        """
        keys = [sha256(text.encode()).hexdigest() for text in texts]
        new = {key: text for key, text in zip(keys, texts, strict=True) if self._read(key) is None}
        for batch in batched(new.items(), SAVE_EVERY, strict=False):
            encoded = self._encode([text for _, text in batch])
            rows = [
                (key, array("f", vector).tobytes())
                for (key, _), vector in zip(batch, encoded, strict=True)
            ]
            with self._db:
                self._db.executemany("INSERT INTO vectors VALUES (?, ?)", rows)
        return [_unit(self._stored(key)) for key in keys]

    def _stored(self, key: str) -> Vector:
        vector = self._read(key)
        if vector is None:
            raise KeyError(key)
        return vector

    def _read(self, key: str) -> Vector | None:
        row = cast(
            tuple[bytes] | None,
            self._db.execute("SELECT vector FROM vectors WHERE key = ?", (key,)).fetchone(),
        )
        return None if row is None else array("f", row[0])


def _unit(vector: Vector) -> Vector:
    length = hypot(*vector)
    return array("f", (x / length for x in vector))


def nearest(query: Vector, vectors: list[Vector]) -> list[int]:
    """Positions of the vectors, the most similar to the query first.

    The vectors have length 1 (`VectorStore.vectors`), so the sum of products is their cosine
    similarity.
    """
    similarity = [sumprod(query, vector) for vector in vectors]
    return sorted(range(len(vectors)), key=lambda n: -similarity[n])
