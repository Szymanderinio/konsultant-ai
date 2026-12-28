"""`data/sources.toml`: which documents make the corpus, and how to tell a download is right."""

import re
import tomllib
from pathlib import Path
from typing import ClassVar, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, field_validator

Scope = Literal["oc", "ac", "assistance"]


class Source(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9-]+$")
    scope: Scope
    publisher: str
    title: str
    url: str = Field(pattern=r"^https://")
    sha256: str
    pages: int = Field(gt=0)
    # Tables that would mislead the search or the answer; the reason is in the file (decision 0012).
    skipped_table_pages: tuple[int, ...] = ()

    @field_validator("sha256")
    @classmethod
    def _hex_digest(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return value


def load_sources(path: Path) -> list[Source]:
    data = cast(dict[str, list[dict[str, object]]], tomllib.loads(path.read_text(encoding="utf-8")))
    sources = [Source.model_validate(item) for item in data.get("document", [])]
    ids = [s.id for s in sources]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise ValueError(f"duplicate document ids: {', '.join(duplicates)}")
    return sources


def insurers(sources: list[Source]) -> set[str]:
    return {source.publisher for source in sources if source.scope != "oc"}


def documents_for(insurer: str, sources: list[Source]) -> set[str]:
    """What a customer of this insurer may be told from: its own terms and the shared OC statute."""
    return {s.id for s in sources if s.publisher == insurer or s.scope == "oc"}
