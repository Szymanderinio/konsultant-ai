"""The three ways to cut a document. One word counts as one token, so every case can be read."""

import random

import pytest

from konsultant_ai.corpus.blocks import Block
from konsultant_ai.retrieval.chunking import (
    CHUNKERS,
    Chunk,
    by_heading,
    by_paragraph,
    by_size,
    chunks_to_index,
)


def words(text: str) -> int:
    return len(text.split())


def heading(text: str, page: int = 1) -> Block:
    return Block(text=text, is_heading=True, page=page)


def paragraph(text: str, page: int = 1) -> Block:
    return Block(text=text, is_heading=False, page=page)


# by size: a window over the words, blind to the layout


def test_by_size_repeats_the_last_words_of_the_previous_chunk() -> None:
    blocks = [paragraph("a b c d e f g h i j")]
    assert by_size(blocks, 4, 1, words) == ["a b c d", "d e f g", "g h i j"]


def test_by_size_without_overlap_repeats_nothing() -> None:
    blocks = [paragraph("a b c d e f g h i j")]
    assert by_size(blocks, 4, 0, words) == ["a b c d", "e f g h", "i j"]


def test_by_size_cuts_across_headings_and_paragraphs() -> None:
    blocks = [paragraph("a b"), heading("Kradzież"), paragraph("c d")]
    assert by_size(blocks, 4, 0, words) == ["a b Kradzież c", "d"]


def test_overlap_keeps_an_answer_whole_that_the_cut_goes_through() -> None:
    blocks = [paragraph("Kradzież zgłoś od razu policji, a do PZU następnego dnia.")]
    answer = "a do PZU następnego dnia."
    assert not any(answer in chunk for chunk in by_size(blocks, 7, 0, words))
    assert any(answer in chunk for chunk in by_size(blocks, 7, 2, words))


# by paragraph: whole neighbouring paragraphs, as many as fit


def test_by_paragraph_does_not_cut_a_paragraph_that_fits() -> None:
    blocks = [paragraph("a b c"), paragraph("d e"), paragraph("f g h")]
    assert by_paragraph(blocks, 6, 0, words) == ["a b c d e", "f g h"]


def test_by_paragraph_repeats_only_whole_paragraphs() -> None:
    blocks = [paragraph("a b c"), paragraph("d e"), paragraph("f g h")]
    assert by_paragraph(blocks, 6, 2, words) == ["a b c d e", "d e f g h"]
    assert by_paragraph(blocks, 6, 1, words) == ["a b c d e", "f g h"]


def test_by_paragraph_cuts_a_too_long_paragraph_by_size_with_the_overlap() -> None:
    blocks = [paragraph("a b c d e f"), paragraph("g")]
    assert by_paragraph(blocks, 4, 1, words) == ["a b c d", "d e f g"]


def test_overlap_gives_way_when_the_next_paragraph_would_not_fit() -> None:
    # Repeating "d e" leaves no room for the next paragraph: the chunk would hold only a copy.
    blocks = [paragraph("a b c"), paragraph("d e"), paragraph("f g h i j")]
    assert by_paragraph(blocks, 6, 2, words) == ["a b c d e", "f g h i j"]


# by heading: a chunk stays inside one section


def test_by_heading_never_mixes_two_sections() -> None:
    blocks = [heading("Kradzież"), paragraph("a b"), heading("Holowanie"), paragraph("c d")]
    assert by_heading(blocks, 10, 3, words) == ["Kradzież a b", "Holowanie c d"]


def test_by_heading_keeps_a_chapter_title_with_its_first_section() -> None:
    blocks = [heading("Rozdział 1"), heading("Kradzież"), paragraph("a b")]
    assert by_heading(blocks, 10, 0, words) == ["Rozdział 1 Kradzież a b"]


def test_by_heading_keeps_the_text_before_the_first_heading() -> None:
    blocks = [paragraph("a b"), heading("Kradzież"), paragraph("c d")]
    assert by_heading(blocks, 10, 0, words) == ["a b", "Kradzież c d"]


def test_by_heading_cuts_a_long_section_by_paragraph() -> None:
    blocks = [heading("Kradzież"), paragraph("a b c"), paragraph("d e"), paragraph("f g")]
    assert by_heading(blocks, 6, 2, words) == ["Kradzież a b c d e", "d e f g"]


@pytest.mark.parametrize(
    "title",
    [
        ["§ 12. Wariant Plus"],
        ["Zakres ubezpieczenia § 3"],
        ["ROZDZIAŁ II"],
        ["Rozdział 3", "Składka"],
    ],
)
def test_by_heading_puts_the_chapter_title_in_front_of_every_chunk(title: list[str]) -> None:
    blocks = [*map(heading, title), paragraph("a b c"), heading("Holowanie"), paragraph("d e f g")]
    chapter = " ".join(title)

    chunks = by_heading(blocks, words(chapter) + 4, 0, words)

    assert chunks == [f"{chapter} a b c", f"{chapter} Holowanie", f"{chapter} d e f g"]


def test_by_heading_changes_the_title_with_the_chapter() -> None:
    blocks = [
        paragraph("wstęp"),
        heading("§ 1"), paragraph("a"), heading("Kradzież z § 9 umowy"), paragraph("b"),
        heading("§ 2"), paragraph("c"), heading("Szkoda"), paragraph("d"),
    ]  # fmt: skip
    assert by_heading(blocks, 10, 0, words) == [
        "wstęp", "§ 1 a", "§ 1 Kradzież z § 9 umowy b", "§ 2 c", "§ 2 Szkoda d",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("title", "first", "second"),
    [
        (["§ 9. Wypłata"], "Kradzież", "Szkoda całkowita"),
        (["WYPŁATA", "§ 9"], "Kradzież", "Szkoda całkowita"),
        (["Rozdział 12", "Świadczenia"], "1. Holowanie", "2. Nocleg"),
    ],
)
def test_the_title_of_a_chapter_ends_before_its_first_subsection(
    title: list[str], first: str, second: str
) -> None:
    blocks = [
        *map(heading, title),
        heading(first), paragraph("a"),
        heading(second), paragraph("b"),
    ]  # fmt: skip
    chapter = " ".join(title)

    assert by_heading(blocks, 10, 0, words) == [f"{chapter} {first} a", f"{chapter} {second} b"]


def test_a_chapter_without_text_does_not_give_its_title_to_the_next_one() -> None:
    blocks = [
        heading("Rozdział 9"), heading("(pominięty)"),
        heading("Rozdział 10"), heading("Przepisy końcowe"), paragraph("a"),
    ]  # fmt: skip
    assert by_heading(blocks, 10, 0, words) == [
        "Rozdział 9 (pominięty)", "Rozdział 10 Przepisy końcowe a",
    ]  # fmt: skip


def test_a_chapter_without_text_keeps_its_title() -> None:
    assert by_heading([heading("§ 7"), heading("(uchylony)")], 10, 0, words) == ["§ 7 (uchylony)"]


def test_a_chunk_that_mentions_its_chapter_still_gets_the_title() -> None:
    blocks = [heading("§ 8"), paragraph("a b c d"), paragraph("jak w § 8 ust. 2")]
    assert by_heading(blocks, 9, 0, words) == ["§ 8 a b c d", "§ 8 jak w § 8 ust. 2"]


# what goes to the index: the same chunks, with the variant beside the text


def test_a_chunk_names_its_variant_beside_the_text_until_the_next_chapter() -> None:
    blocks = [
        heading("Zakres § 3"), paragraph("wspólne"),
        heading("WARIANT KOMFORT"), paragraph("4 dni"),
        heading("WARIANT VIP"), paragraph("15 dni"), heading("Hotel"), paragraph("3 doby"),
        heading("§ 4"), paragraph("wyłączenia"),
    ]  # fmt: skip

    chunks = chunks_to_index({"uniqa": blocks}, words)

    assert [(chunk.variant, chunk.text) for chunk in chunks] == [
        ("", "Zakres § 3 wspólne"),
        ("WARIANT KOMFORT", "Zakres § 3 WARIANT KOMFORT 4 dni"),
        ("WARIANT VIP", "Zakres § 3 WARIANT VIP 15 dni"),
        ("WARIANT VIP", "Zakres § 3 Hotel 3 doby"),
        ("", "§ 4 wyłączenia"),
    ]


def test_the_chunks_in_the_index_repeat_the_end_of_the_one_before() -> None:
    sentences = [f"zdanie{n} " + "słowo " * 59 for n in range(10)]  # 60 words each

    first, second = chunks_to_index({"uniqa": [paragraph(s.strip()) for s in sentences]}, words)

    assert (first.text.split()[0], words(first.text)) == ("zdanie0", 420)
    assert second.text.split()[0] == "zdanie6"  # the last of the first chunk: 60 of the 90 words


def test_a_chunk_names_the_insurance_of_its_part_until_the_next_part() -> None:
    blocks = [
        heading("ROZDZIAŁ II"), heading("PZU AUTO AC"), heading("§ 7"), paragraph("a"),
        heading("SUMA § 8"), paragraph("b"),
        heading("ROZDZIAŁ III"), heading("OCHRONA"), heading("§ 21"), paragraph("c"),
    ]  # fmt: skip

    chunks = chunks_to_index({"pzu": blocks}, words)

    page_1 = ((0, 1),)
    assert chunks == [
        Chunk("pzu", "ROZDZIAŁ II PZU AUTO AC § 7 a", "ROZDZIAŁ II PZU AUTO AC", page_1, 28),
        Chunk("pzu", "SUMA § 8 b", "ROZDZIAŁ II PZU AUTO AC", page_1, 9),
        Chunk("pzu", "ROZDZIAŁ III OCHRONA § 21 c", "ROZDZIAŁ III OCHRONA", page_1, 26),
    ]
    assert [chunk.text[chunk.title :] for chunk in chunks] == ["a", "b", "c"]


def test_a_chapter_without_a_text_has_no_text_after_its_title() -> None:
    [chunk] = chunks_to_index({"pzu": [heading("§ 7 Uchylony")]}, words)
    assert (chunk.text, chunk.title) == ("§ 7 Uchylony", 0)


def test_a_chunk_knows_where_its_paragraphs_and_items_start() -> None:
    blocks = [
        heading("§ 5"), paragraph("Holujemy pojazd:"), paragraph("po awarii, do 150 km,"),
        paragraph("po kradzieży."),
    ]  # fmt: skip

    [chunk] = chunks_to_index({"pzu": blocks}, words)

    # Not the first one: it goes on from the title of the chapter, and a quote skips the title.
    assert [chunk.text[start:] for start in chunk.items] == [
        "po awarii, do 150 km, po kradzieży.",
        "po kradzieży.",
    ]


@pytest.mark.parametrize(
    ("first", "second", "is_item"),
    [
        ("zgłoś kradzież nie później niż", "w najbliższym dniu roboczym;", False),
        ("zapłacimy do 100 EURO lub", "odholujemy pojazd;", True),
        ("pojazd uczestniczył w wyścigu,", "kierowca był pod wpływem alkoholu,", True),
        ("holowanie (do 150 km)", "nocleg w hotelu", True),
        ("zapłacimy za parking oraz", "odholujemy pojazd;", True),
        ("holujemy pojazd i", "płacimy za parking;", True),
        ("odholujemy pojazd z drogi", "publicznej do warsztatu;", False),
        ("Holujemy pojazd", "Płacimy za parking", True),
        ("Pakiet: Max | Limit: tak", "parking | Limit: nie", True),
    ],
)
def test_a_line_that_goes_on_over_a_column_or_a_page_starts_no_item(
    first: str, second: str, is_item: bool
) -> None:
    [chunk] = chunks_to_index({"pzu": [paragraph(first, 1), paragraph(second, 2)]}, words)
    assert [chunk.text[start:] for start in chunk.items] == [second] * is_item


def test_the_text_under_a_heading_is_an_item_even_with_a_small_letter() -> None:
    blocks = [paragraph("Umowa trwa rok."), heading("Szczegóły"), paragraph("jako pierwsze:")]
    chunks = chunks_to_index({"pzu": blocks}, words)
    assert [chunk.text[start:] for chunk in chunks for start in chunk.items] == ["jako pierwsze:"]


def test_a_paragraph_longer_than_a_chunk_starts_no_item_where_it_is_cut() -> None:
    long = paragraph(" ".join(f"w{n}" for n in range(25)))

    chunks = chunks_to_index({"pzu": [long, paragraph("Koniec")]}, lambda text: words(text) * 45)

    starts = [chunk.text[start:].split()[0] for chunk in chunks for start in chunk.items]
    assert starts == ["Koniec"]


def test_a_chunk_knows_the_page_of_every_place_in_its_text() -> None:
    blocks = [
        heading("§ 5", 4), paragraph("a b c d", 4), paragraph("e f g h", 5),
        paragraph(" ".join(f"w{n}" for n in range(12)), 6),  # longer than a chunk: cut by size
    ]  # fmt: skip

    chunks = chunks_to_index({"pzu": blocks}, lambda text: words(text) * 45)  # 10 words fit

    pages = [{word: c.page_at(c.text.index(word)) for word in c.text.split()} for c in chunks]
    # The title comes from the page where the chapter starts, on every chunk.
    assert [page["§"] for page in pages] == [4] * len(chunks)
    assert (pages[0]["a"], pages[0]["e"]) == (4, 5)
    cut = {word: page for of_chunk in pages for word, page in of_chunk.items() if "w" in word}
    assert cut == {f"w{n}": 6 for n in range(12)}


# what holds for every way of cutting


@pytest.mark.parametrize("name", CHUNKERS)
def test_chunks_fit_lose_no_word_and_are_never_only_a_copy(name: str) -> None:
    rng = random.Random(9)  # noqa: S311 - test data, not a secret
    for _ in range(200):
        numbers = iter(range(10_000))
        blocks = [
            Block(
                text=" ".join(f"w{next(numbers)}" for _ in range(rng.randint(1, 30))),
                is_heading=rng.random() < 0.2,
                page=1,
            )
            for _ in range(rng.randint(1, 20))
        ]
        size = rng.randint(4, 25)
        chunks = CHUNKERS[name](blocks, size, rng.randint(0, size - 1), words)

        assert max(words(chunk) for chunk in chunks) <= size
        seen: list[str] = []
        for chunk in chunks:
            new = [word for word in chunk.split() if word not in seen]
            assert new, "a chunk that only repeats earlier text"
            seen += new
        assert seen == " ".join(block.text for block in blocks).split()


@pytest.mark.parametrize("name", CHUNKERS)
def test_no_text_gives_no_chunks(name: str) -> None:
    assert CHUNKERS[name]([], 4, 1, words) == []


def test_an_overlap_as_long_as_the_chunk_is_refused() -> None:
    with pytest.raises(ValueError, match="overlap 4 must be smaller than the chunk size 4"):
        by_size([paragraph("a b c d e")], 4, 4, words)


def test_a_word_longer_than_a_chunk_is_refused() -> None:
    with pytest.raises(ValueError, match="a word of 9 tokens does not fit in a chunk of 4"):
        by_size([paragraph("a brokerski")], 4, 0, lambda text: len(text))
