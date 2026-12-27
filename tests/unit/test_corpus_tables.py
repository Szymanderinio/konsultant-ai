"""A table row has to make sense alone: a chunk can hold one row without the header above it."""

from konsultant_ai.corpus.tables import table_rows


def cell(text: str, header: bool = False, section: bool = False) -> dict[str, object]:
    return {"text": text, "column_header": header, "row_section": section}


def table(*rows: list[tuple[dict[str, object], int]]) -> dict[str, object]:
    """A table as Docling writes it: a merged cell is repeated in every column it covers."""
    grid: list[list[dict[str, object]]] = []
    for row in rows:
        line: list[dict[str, object]] = []
        for content, width in row:
            line += [{**content, "start_col_offset_idx": len(line)}] * width
        grid.append(line)
    return {"data": {"grid": grid}}


def test_every_row_names_its_columns() -> None:
    # PZU, page 10: "45%" alone answers nothing.
    rows = table_rows(
        table(
            [(cell("Okres eksploatacji", header=True), 1), (cell("Pomniejszenie", header=True), 1)],
            [(cell("do 3 lat"), 1), (cell("30%"), 1)],
            [(cell("powyżej 3 do 5 lat"), 1), (cell("45%"), 1)],
        )
    )

    assert rows == [
        "Okres eksploatacji: do 3 lat | Pomniejszenie: 30%",
        "Okres eksploatacji: powyżej 3 do 5 lat | Pomniejszenie: 45%",
    ]


def test_a_merged_cell_belongs_to_every_column_it_covers() -> None:
    # Generali, page 10: with one name, the limit would look like it is only in the cheaper variant.
    rows = table_rows(
        table(
            [
                (cell(""), 1),
                (cell("Optymalny", header=True), 1),
                (cell("Optymalny Plus", header=True), 1),
            ],
            [(cell("holowanie po wypadku"), 1), (cell("bez limitu"), 2)],
        )
    )

    assert rows == ["holowanie po wypadku | Optymalny, Optymalny Plus: bez limitu"]


def test_a_second_header_replaces_the_first_one() -> None:
    # Generali, page 10: the variants are named halfway down, under a title across the whole table.
    rows = table_rows(
        table(
            [(cell("Strefa podróży", header=True), 1), (cell("Suma", header=True), 1)],
            [(cell("Polska"), 1), (cell("8 000 zł"), 1)],
            [(cell("Limity świadczeń", section=True), 2)],
            [(cell(""), 1), (cell("Optymalny", header=True), 1)],
            [(cell("samochód zastępczy"), 1), (cell("5 dni"), 1)],
        )
    )

    assert rows == [
        "Strefa podróży: Polska | Suma: 8 000 zł",
        "Limity świadczeń",
        "samochód zastępczy | Optymalny: 5 dni",
    ]


def test_empty_cells_and_empty_tables_give_no_text() -> None:
    assert table_rows(table([(cell("Autocasco"), 1), (cell(" "), 1)])) == ["Autocasco"]
    assert table_rows(table([(cell(""), 1)])) == []


def test_a_word_cut_at_the_end_of_a_line_is_one_word_again() -> None:
    # Docling joins such words in paragraphs, not in cells. A dash between words stays.
    rows = table_rows(table([(cell("Warsztat part- nerski - do 3 dni"), 1)]))

    assert rows == ["Warsztat partnerski - do 3 dni"]
