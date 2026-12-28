"""No word of an answer comes out before the sentences it rests on are known."""

import json

import pytest

from konsultant_ai.answering.reply import CheckedReply, Citation, NoAnswerError, cited
from konsultant_ai.corpus.sources import Disputed, Source
from konsultant_ai.retrieval.chunking import Chunk

FIRST = Chunk(
    "oc",
    "Składka jest płatna z góry. Masz 7 dni\nna zgłoszenie szkody. Potem dostaniesz mniej.",
    "",
    ((0, 3), (28, 4)),
)
SECOND = Chunk("ac", "Pakiet obejmuje auto zastępcze.", "Max", ((0, 9),))
PASSAGES = [FIRST, SECOND]  # sentences 1, 2, 3 and 4


def reply(sentences: list[int], answer: str) -> str:
    return json.dumps({"sentences": sentences, "answer": answer}, ensure_ascii=False)


def disputed(page: int, words: str) -> dict[str, Source]:
    mark = Disputed(pages=(page,), words=(words,))
    return {
        name: Source(
            id=name, scope="oc", publisher="Sejm", title="Ustawa", url="https://example.com",
            sha256="0" * 64, pages=9, disputed=(mark,) if name == "oc" else (),
        )
        for name in ("oc", "ac")
    }  # fmt: skip


SOURCES = disputed(9, "słowa, których nie ma")


def pieces(checked: CheckedReply, raw: str) -> list[str]:
    return [checked.add(character) for character in raw]


def read_whole(raw: str) -> None:
    checked = CheckedReply(PASSAGES, SOURCES)
    _ = pieces(checked, raw)
    checked.end()


def test_a_number_becomes_the_text_of_the_terms_with_its_place() -> None:
    assert cited([4, 2], PASSAGES, SOURCES) == [
        Citation("oc", "", 4, "Masz 7 dni\nna zgłoszenie szkody."),
        Citation("ac", "Max", 9, "Pakiet obejmuje auto zastępcze."),
    ]


def test_neighbours_become_one_quote_but_never_across_two_passages() -> None:
    assert cited([3, 4, 2, 3], PASSAGES, SOURCES) == [
        Citation("oc", "", 4, "Masz 7 dni\nna zgłoszenie szkody. Potem dostaniesz mniej."),
        Citation("ac", "Max", 9, "Pakiet obejmuje auto zastępcze."),
    ]


def test_neighbours_on_two_pages_are_two_quotes_each_with_its_page() -> None:
    assert cited([1, 2], PASSAGES, SOURCES) == [
        Citation("oc", "", 3, "Składka jest płatna z góry."),
        Citation("oc", "", 4, "Masz 7 dni\nna zgłoszenie szkody."),
    ]


def test_a_quote_leaves_out_the_title_put_in_front_of_the_text() -> None:
    title = "§ 5. Wyłączenia "  # from page 4, and the text from page 5
    chunk = Chunk("ac", f"{title}AC nie obejmuje rajdów.", "", ((0, 4), (16, 5)), len(title))
    assert cited([1], [chunk], SOURCES) == [Citation("ac", "", 5, "AC nie obejmuje rajdów.")]


def test_a_title_from_the_page_before_does_not_split_the_quote() -> None:
    title = "§ 5. Wyłączenia "  # from page 4, and the text from page 5
    text = "AC nie obejmuje rajdów. Nie obejmuje też jazd próbnych."
    chunk = Chunk("ac", title + text, "", ((0, 4), (16, 5)), len(title))
    assert cited([1, 2], [chunk], SOURCES) == [Citation("ac", "", 5, text)]


def test_sentences_with_another_one_between_them_are_two_quotes() -> None:
    text = "Masz na to 7 dni. Potem dostaniesz mniej pieniędzy. Zgłoś szkodę przez telefon."
    chunk = Chunk("oc", text, "", ((0, 3),))
    assert [quote.text for quote in cited([1, 3], [chunk], SOURCES)] == [
        "Masz na to 7 dni.",
        "Zgłoś szkodę przez telefon.",
    ]


def test_two_passages_are_two_quotes_also_when_their_positions_meet() -> None:
    text = "Masz na to 7 dni. Potem dostaniesz mniej."
    passages = [Chunk("oc", text, "", ((0, 3),)), Chunk("ac", text, "", ((0, 3),))]
    assert [(q.document, q.text) for q in cited([1, 4], passages, SOURCES)] == [
        ("oc", "Masz na to 7 dni."),
        ("ac", "Potem dostaniesz mniej."),
    ]


def test_a_title_alone_is_quoted_as_it_is() -> None:
    title = "§ 5. Rajdy są wyłączone z AC. "
    chunk = Chunk("ac", f"{title}Nie obejmuje też jazd próbnych.", "", ((0, 4),), len(title))
    assert cited([1], [chunk], SOURCES) == [Citation("ac", "", 4, title.strip())]


@pytest.mark.parametrize("number", [0, 5, -1])
def test_a_number_that_no_sentence_has_is_not_cited(number: int) -> None:
    with pytest.raises(NoAnswerError) as stopped:
        _ = cited([1, number], PASSAGES, SOURCES)
    assert stopped.value.reason == "broken"


def test_the_answer_comes_out_piece_by_piece_after_its_sentences() -> None:
    checked = CheckedReply(PASSAGES, SOURCES)
    shown = pieces(checked, reply([2], "Masz 7 dni.\nZgłoś szkodę."))
    checked.end()
    assert "".join(shown) == "Masz 7 dni.\nZgłoś szkodę."
    assert len([piece for piece in shown if piece]) > 10
    assert [citation.page for citation in checked.citations] == [4]


def test_white_space_around_the_reply_changes_nothing() -> None:
    checked = CheckedReply(PASSAGES, SOURCES)
    assert "".join(pieces(checked, "\n " + reply([2], "Masz 7 dni.") + "\n")) == "Masz 7 dni."
    checked.end()


def test_a_blank_answer_shows_nothing_and_is_broken() -> None:
    checked = CheckedReply(PASSAGES, SOURCES)
    raw = reply([2], " \n")
    assert pieces(checked, raw) == [""] * len(raw)
    with pytest.raises(NoAnswerError) as stopped:
        checked.end()
    assert (stopped.value.reason, checked.answer) == ("broken", "")


@pytest.mark.parametrize(
    ("sentences", "page", "words"),
    [
        ([2], 4, "7 dni na zgłoszenie"),  # there is a line break in the passage
        ([1, 2], 4, "7 dni na zgłoszenie"),  # one quote with the sentence from the page before
    ],
)
def test_a_disputed_sentence_stops_the_reply_before_its_first_word(
    sentences: list[int], page: int, words: str
) -> None:
    checked = CheckedReply(PASSAGES, disputed(page, words))
    with pytest.raises(NoAnswerError) as stopped:
        _ = pieces(checked, reply(sentences, "Masz 7 dni."))
    assert (stopped.value.reason, checked.answer) == ("disputed", "")


def test_the_title_of_a_chunk_does_not_make_its_sentence_disputed() -> None:
    title = "§ 12. Assistance "  # from page 7, and the text from page 11
    chunk = Chunk("oc", title + "Auto dostaniesz na 4 dni.", "", ((0, 7), (17, 11)), len(title))
    [quote] = cited([1], [chunk], disputed(9, "na 4 dni"))
    assert quote.page == 11


def test_a_disputed_sentence_can_start_on_the_page_before() -> None:
    crosses = Chunk("oc", "Auto zastępcze dostaniesz na 4 dni w roku.", "", ((0, 8), (29, 9)))
    with pytest.raises(NoAnswerError) as stopped:
        _ = cited([1], [crosses], disputed(9, "na 4 dni"))
    assert stopped.value.reason == "disputed"


@pytest.mark.parametrize(
    ("sentences", "page", "words"),
    [([2], 3, "7 dni"), ([2], 4, "auto zastępcze"), ([4], 9, "auto zastępcze"), ([1], 4, "7 dni")],
)
def test_other_sentences_of_a_disputed_document_are_quoted(
    sentences: list[int], page: int, words: str
) -> None:
    checked = CheckedReply(PASSAGES, disputed(page, words))
    assert "".join(pieces(checked, reply(sentences, "Masz 7 dni."))) == "Masz 7 dni."


def test_a_number_that_does_not_exist_stops_the_reply_before_its_first_word() -> None:
    checked = CheckedReply(PASSAGES, SOURCES)
    raw = reply([2, 17], "Masz 14 dni.")
    before = raw.index('"answer"')
    assert pieces(checked, raw[:before]) == [""] * before
    with pytest.raises(NoAnswerError) as stopped:
        _ = pieces(checked, raw[before:])
    assert stopped.value.reason == "broken"


def test_no_sentences_mean_that_the_terms_do_not_say() -> None:
    with pytest.raises(NoAnswerError) as stopped:
        _ = pieces(CheckedReply(PASSAGES, SOURCES), reply([], "Warunki o tym nie mówią."))
    assert stopped.value.reason == "not_in_terms"


def test_sentences_taken_back_after_the_answer_break_the_reply() -> None:
    checked = CheckedReply(PASSAGES, SOURCES)
    _ = checked.add('{"sentences":[2],"answer":"Masz 7 dni."')
    _ = checked.add(',"sentences":[]}')
    with pytest.raises(NoAnswerError) as stopped:
        checked.end()
    assert stopped.value.reason == "broken"


def test_an_empty_reply_is_read_to_its_end() -> None:
    # The provider counts the tokens in the last piece of the stream.
    checked = CheckedReply(PASSAGES, SOURCES)
    raw = reply([], "")
    assert pieces(checked, raw) == [""] * len(raw)
    with pytest.raises(NoAnswerError) as stopped:
        checked.end()
    assert stopped.value.reason == "not_in_terms"


@pytest.mark.parametrize(
    "raw",
    [
        '{"answer": "Masz 7 dni.", "sentences": []}',  # the answer before its sentences
        '{"sentences": ["one"], "answer": "Masz 7 dni."}',
        "Masz 7 dni.",
        reply([2], "Masz 7 dni.")[:-2],  # cut off
        reply([2], ""),
        '{"sentences": [2], "answer": "Masz 7 dni.", "sure": false}',
        '{"sentences": [2, 3, 2, 3, 2, 3',  # numbers without an end
        "",
    ],
)
def test_a_reply_of_another_shape_is_broken(raw: str) -> None:
    with pytest.raises(NoAnswerError) as stopped:
        read_whole(raw)
    assert stopped.value.reason == "broken"
