"""No word of an answer comes out before the sentences it rests on are known."""

import json

import pytest

from konsultant_ai.answering.reply import CheckedReply, Citation, NoAnswerError, cited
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


def pieces(checked: CheckedReply, raw: str) -> list[str]:
    return [checked.add(character) for character in raw]


def read_whole(raw: str) -> None:
    checked = CheckedReply(PASSAGES)
    _ = pieces(checked, raw)
    checked.end()


def test_a_number_becomes_the_text_of_the_terms_with_its_place() -> None:
    assert cited([4, 2], PASSAGES) == [
        Citation("oc", "", 4, "Masz 7 dni\nna zgłoszenie szkody."),
        Citation("ac", "Max", 9, "Pakiet obejmuje auto zastępcze."),
    ]


def test_neighbours_become_one_quote_but_never_across_two_passages() -> None:
    assert cited([3, 4, 2, 3], PASSAGES) == [
        Citation("oc", "", 4, "Masz 7 dni\nna zgłoszenie szkody. Potem dostaniesz mniej."),
        Citation("ac", "Max", 9, "Pakiet obejmuje auto zastępcze."),
    ]


def test_a_quote_leaves_out_the_title_put_in_front_of_the_text() -> None:
    title = "§ 5. Wyłączenia "  # from page 4, and the text from page 5
    chunk = Chunk("ac", f"{title}AC nie obejmuje rajdów.", "", ((0, 4), (16, 5)), len(title))
    assert cited([1], [chunk]) == [Citation("ac", "", 5, "AC nie obejmuje rajdów.")]


def test_a_title_alone_is_quoted_as_it_is() -> None:
    title = "§ 5. Rajdy są wyłączone z AC. "
    chunk = Chunk("ac", f"{title}Nie obejmuje też jazd próbnych.", "", ((0, 4),), len(title))
    assert cited([1], [chunk]) == [Citation("ac", "", 4, title.strip())]


@pytest.mark.parametrize("number", [0, 5, -1])
def test_a_number_that_no_sentence_has_is_not_cited(number: int) -> None:
    assert cited([1, number], PASSAGES) is None


def test_the_answer_comes_out_piece_by_piece_after_its_sentences() -> None:
    checked = CheckedReply(PASSAGES)
    shown = pieces(checked, reply([2], "Masz 7 dni.\nZgłoś szkodę."))
    checked.end()
    assert "".join(shown) == "Masz 7 dni.\nZgłoś szkodę."
    assert len([piece for piece in shown if piece]) > 10
    assert [citation.page for citation in checked.citations] == [4]


def test_a_number_that_does_not_exist_stops_the_reply_before_its_first_word() -> None:
    checked = CheckedReply(PASSAGES)
    raw = reply([2, 17], "Masz 14 dni.")
    before = raw.index('"answer"')
    assert pieces(checked, raw[:before]) == [""] * before
    with pytest.raises(NoAnswerError) as stopped:
        _ = pieces(checked, raw[before:])
    assert stopped.value.reason == "broken"


def test_no_sentences_mean_that_the_terms_do_not_say() -> None:
    with pytest.raises(NoAnswerError) as stopped:
        _ = pieces(CheckedReply(PASSAGES), reply([], "Warunki o tym nie mówią."))
    assert stopped.value.reason == "not_in_terms"


def test_an_empty_reply_is_read_to_its_end() -> None:
    # The provider counts the tokens in the last piece of the stream.
    checked = CheckedReply(PASSAGES)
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
        '{"sentences": [2, 3, 2, 3, 2, 3',  # numbers without an end
        "",
    ],
)
def test_a_reply_of_another_shape_is_broken(raw: str) -> None:
    with pytest.raises(NoAnswerError) as stopped:
        read_whole(raw)
    assert stopped.value.reason == "broken"
