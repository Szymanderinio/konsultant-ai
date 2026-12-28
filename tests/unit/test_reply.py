"""No word of an answer comes out before every quote has been found in its passage."""

import json

import pytest

from konsultant_ai.answering.reply import CheckedReply, Citation, NoAnswerError, Quote, cite
from konsultant_ai.retrieval.chunking import Chunk

FIRST = Chunk(
    "oc", "Składka jest płatna z góry.\nMasz 7 dni\nna zgłoszenie szkody.", "", ((0, 3), (28, 4))
)
SECOND = Chunk("ac", 'Pakiet "Max" obejmuje auto zastępcze.', "Max", ((0, 9),))
PASSAGES = [FIRST, SECOND]
QUOTE: dict[str, object] = {"passage": 1, "text": "Masz 7 dni na zgłoszenie szkody."}


def reply(quotes: list[dict[str, object]], answer: str) -> str:
    return json.dumps({"quotes": quotes, "answer": answer}, ensure_ascii=False)


def pieces(checked: CheckedReply, raw: str) -> list[str]:
    return [checked.add(character) for character in raw]


def read_whole(raw: str) -> None:
    checked = CheckedReply(PASSAGES)
    pieces(checked, raw)
    checked.end()


def test_a_quote_gets_the_document_the_variant_and_the_page_where_it_starts() -> None:
    assert cite(Quote(passage=1, text="Masz 7 dni na zgłoszenie szkody."), PASSAGES) == Citation(
        document="oc", variant="", page=4, text="Masz 7 dni\nna zgłoszenie szkody."
    )


@pytest.mark.parametrize(
    ("passage", "text"),
    [
        (1, "Masz 14 dni na zgłoszenie szkody."),  # one number changed
        (1, "Składka jest płatna z góry. Na zgłoszenie szkody."),  # joined from two places
        (2, "Masz 7 dni na zgłoszenie szkody."),  # from another passage
        (0, "Masz 7 dni na zgłoszenie szkody."),
        (3, "Masz 7 dni na zgłoszenie szkody."),
        (1, "  "),
    ],
)
def test_a_quote_that_is_not_in_its_passage_is_not_cited(passage: int, text: str) -> None:
    assert cite(Quote(passage=passage, text=text), PASSAGES) is None


def test_the_style_of_the_quotation_marks_does_not_count() -> None:
    citation = cite(Quote(passage=2, text="Pakiet „Max” obejmuje auto zastępcze."), PASSAGES)
    assert citation is not None
    assert citation.text == 'Pakiet "Max" obejmuje auto zastępcze.'


def test_the_answer_comes_out_piece_by_piece_after_its_quotes() -> None:
    checked = CheckedReply(PASSAGES)
    raw = reply([QUOTE], "Masz 7 dni.\nZgłoś szkodę.")
    shown = pieces(checked, raw)
    checked.end()
    assert "".join(shown) == "Masz 7 dni.\nZgłoś szkodę."
    assert len([piece for piece in shown if piece]) > 10
    assert [citation.page for citation in checked.citations] == [4]


def test_a_made_up_quote_stops_the_reply_before_its_first_word() -> None:
    checked = CheckedReply(PASSAGES)
    raw = reply([QUOTE, {"passage": 1, "text": "Masz 14 dni."}], "Masz 14 dni.")
    before = raw.index('"answer"')
    assert pieces(checked, raw[:before]) == [""] * before
    with pytest.raises(NoAnswerError) as stopped:
        pieces(checked, raw[before:])
    assert stopped.value.reason == "false_quote"


def test_no_quotes_means_that_the_terms_do_not_say() -> None:
    with pytest.raises(NoAnswerError) as stopped:
        pieces(CheckedReply(PASSAGES), reply([], "Warunki o tym nie mówią."))
    assert stopped.value.reason == "not_in_terms"


@pytest.mark.parametrize(
    "raw",
    [
        '{"answer": "Masz 7 dni.", "quotes": []}',  # the answer before its quotes
        '{"quotes": [{"passage": "one"}], "answer": "Masz 7 dni."}',
        "Masz 7 dni.",
        reply([QUOTE], "Masz 7 dni.")[:-2],  # cut off
        reply([QUOTE], ""),
        "",
    ],
)
def test_a_reply_of_another_shape_is_broken(raw: str) -> None:
    with pytest.raises(NoAnswerError) as stopped:
        read_whole(raw)
    assert stopped.value.reason == "broken"
