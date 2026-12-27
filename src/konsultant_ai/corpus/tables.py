"""The rows of a table as text, each one readable without the rest of the table."""

import re
from itertools import groupby
from typing import TypedDict, cast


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
        if any(cell["column_header"] for cell in row):
            names = [_clean(cell["text"]) if cell["column_header"] else "" for cell in row]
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
    """Docling joins a word cut at a line end ("part- nerski") in paragraphs, but not in cells."""
    return re.sub(r"(?<=[a-ząćęłńóśźż])- (?=[a-ząćęłńóśźż])", "", text).strip()
