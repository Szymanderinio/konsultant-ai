"""One question scored by hand, and a README table that replaces only itself."""

import pytest

from konsultant_ai.evaluation.compare import END, START, Score, put_table, score, table_row
from konsultant_ai.evaluation.golden import GoldenItem
from konsultant_ai.retrieval.chunking import Chunk

QUOTE = "zgłosić ją policji niezwłocznie"
ITEM = GoldenItem(
    id="q001",
    lang="pl",
    kind="answerable",
    question="Ukradli mi auto, co teraz?",
    document="pzu-auto",
    page=1,
    quote=QUOTE,
    answer="Zgłoś kradzież policji od razu.",
    insurer="PZU",
)
ANSWER = Chunk("pzu-auto", f"Kradzież należy {QUOTE}.")
OTHER = Chunk("pzu-auto", "Holowanie do 150 km.")


def test_the_answer_in_third_place() -> None:
    result = score(ITEM, [OTHER, OTHER, ANSWER, OTHER])
    assert (result.recall, result.reciprocal_rank, result.ndcg) == pytest.approx((1, 1 / 3, 0.5))


def test_the_answer_in_sixth_place_is_a_miss() -> None:
    result = score(ITEM, [OTHER] * 5 + [ANSWER])
    assert (result.recall, result.reciprocal_rank, result.ndcg) == (0, 0, 0)


def test_a_quote_cut_in_two_is_a_miss() -> None:
    halves = [Chunk("pzu-auto", "należy zgłosić ją"), Chunk("pzu-auto", "policji niezwłocznie")]
    assert score(ITEM, halves).recall == 0


def test_the_same_words_in_another_document_are_not_the_answer() -> None:
    assert score(ITEM, [Chunk("allianz-ac", ANSWER.text)]).recall == 0


def test_a_second_copy_of_the_answer_changes_nothing() -> None:
    # The overlap put the quote in two chunks; the lower copy is past the first five.
    assert score(ITEM, [ANSWER, *[OTHER] * 5, ANSWER]) == score(ITEM, [ANSWER, OTHER])


def test_a_table_row_counts_each_language_apart() -> None:
    scores = [Score("pl", 1, 1, 1), Score("pl", 0, 0, 0), Score("en", 1, 0.5, 0.6)]
    assert table_row("bge-m3", "heading", 619, scores) == (
        "| bge-m3 | by heading | 619 | 0.67 (2 of 3) | 0.50 | 0.53 | 1 of 2 | 1 of 1 |"
    )


def test_the_table_replaces_only_the_text_between_the_markers() -> None:
    readme = f"# Title\n\n{START}\n\nold\n\n{END}\n\nrest\n"
    assert put_table(readme, "new") == f"# Title\n\n{START}\n\nnew\n\n{END}\n\nrest\n"


def test_a_readme_without_the_markers_is_refused() -> None:
    with pytest.raises(ValueError, match="the README has no"):
        put_table("# Title\n", "new")
