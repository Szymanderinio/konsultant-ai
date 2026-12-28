"""The rows of a table as text, each one readable without the rest of the table."""

import re
from itertools import groupby
from typing import TypedDict, cast

CUT_WORD = re.compile(r"(?<=[a-ząćęłńóśźż])- (?=[a-ząćęłńóśźż])(?!(?:i|lub|oraz|albo|a|czy)\b)")


class Cell(TypedDict):
    """The fields of a Docling cell that are read here."""

    text: str
    column_header: bool
    row_section: bool
    start_col_offset_idx: int


def table_rows(table: dict[str, object]) -> list[str]:
    """One line per row, with the name of the column before each cell: "Optymalny: 5 dni".

    A chunk can hold a row without the header, and "5 dni" alone does not say for which variant. A
    merged cell gets the names of all the columns it covers. A header applies until the next one.
    """
    grid = cast(list[list[Cell]], cast(dict[str, object], table["data"])["grid"])
    rows: list[str] = []
    names: list[str] = []
    for row in grid:
        filled = [cell for cell in row if cell["text"].strip()]
        if filled and all(cell["column_header"] for cell in filled):
            names = [_clean(cell["text"]) for cell in row]
            continue
        parts: list[str] = []
        for _, group in groupby(enumerate(row), key=lambda pair: pair[1]["start_col_offset_idx"]):
            covered = list(group)
            cell = covered[0][1]
            text = _clean(cell["text"])
            if not text:
                continue
            over = [names[column] for column, _ in covered if names and names[column]]
            named = over and not cell["row_section"]
            parts.append(f"{', '.join(dict.fromkeys(over))}: {text}" if named else text)
        if parts:
            rows.append(" | ".join(parts))
    return rows


def _clean(text: str) -> str:
    """Join a word cut at the end of a line ("part- nerski"), which Docling does not do in cells.
    "dwu- i trzyletnie" is two words, so the dash before a conjunction stays."""
    return CUT_WORD.sub("", text).strip()
