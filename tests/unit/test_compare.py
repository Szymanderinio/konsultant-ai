"""One question scored by hand, the whole comparison on three tiny documents, and a README table
that replaces only itself."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

from konsultant_ai.corpus.blocks import Block
from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation import compare as module
from konsultant_ai.evaluation.compare import (
    END,
    HEADER,
    START,
    Benchmark,
    Score,
    compare,
    main,
    put_table,
    score,
    table_row,
)
from konsultant_ai.evaluation.golden import GoldenItem
from konsultant_ai.retrieval.chunking import Chunk
from konsultant_ai.retrieval.models import EmbeddingModel
from konsultant_ai.retrieval.vectors import VectorStore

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


def test_the_same_words_under_another_variant_are_not_the_answer() -> None:
    item = ITEM.model_copy(update={"variant": "WARIANT VIP EXTRA"})
    other, right = (
        Chunk(ANSWER.document, ANSWER.text, f"WARIANT {name} EXTRA") for name in ("KOMFORT", "VIP")
    )

    assert score(item, [other]).recall == 0
    assert score(item, [other, right]).reciprocal_rank == pytest.approx(1 / 2)


def test_without_a_variant_on_either_side_the_quote_decides() -> None:
    # Chunks cut by size or by paragraph do not know their variant.
    assert score(ITEM.model_copy(update={"variant": "WARIANT VIP EXTRA"}), [ANSWER]).recall == 1
    in_a_variant = Chunk(ANSWER.document, ANSWER.text, "WARIANT VIP EXTRA")
    assert score(ITEM, [in_a_variant]).recall == 1


def test_a_second_copy_of_the_answer_changes_nothing() -> None:
    # The overlap put the quote in two chunks; the lower copy is past the first five.
    assert score(ITEM, [ANSWER, *[OTHER] * 5, ANSWER]) == score(ITEM, [ANSWER, OTHER])


def test_an_answer_past_the_first_fifty_is_out_of_reach_of_a_reranker() -> None:
    assert score(ITEM, [OTHER] * 49 + [ANSWER]).in_candidates == 1
    assert score(ITEM, [OTHER] * 50 + [ANSWER]).in_candidates == 0


def test_a_table_row_counts_languages_and_documents_apart() -> None:
    english = ITEM.model_copy(update={"lang": "en"})
    statute = ITEM.model_copy(update={"document": "oc-ustawa", "insurer": None})
    scores = [
        Score(ITEM, 1, 1, 1, 1),
        Score(english, 1, 0.5, 0.6, 1),
        Score(statute, 0, 0, 0, 1),
        Score(statute, 0, 0, 0, 0),
    ]
    cells = "0.50 (2 of 4) | 0.38 | 0.40 | 1 of 3 | 1 of 1 | 0 of 2 | 2 of 2 | 3 of 4"
    assert table_row("bge-m3", "heading", 619, scores) == f"| bge-m3 | by heading | 619 | {cells} |"
    # The names stand in the order of the cells above: a swap would mislabel the README table.
    names = "recall@5 | MRR@5 | nDCG@5 | Polish | English | OC statute | AC, assistance"
    titles, line = HEADER
    assert titles == f"| Model | Cut | Chunks | {names} | in the first 50 |"
    assert line == "|" + "---|" * 11


def test_the_table_replaces_only_the_text_between_the_markers() -> None:
    readme = f"# Title\n\n{START}\n\nold\n\n{END}\n\nrest\n"
    assert put_table(readme, "new") == f"# Title\n\n{START}\n\nnew\n\n{END}\n\nrest\n"


@pytest.mark.parametrize("readme", ["# Title\n", f"{START}\n\nold\n", f"old\n\n{END}\n"])
def test_a_readme_without_both_markers_is_refused(readme: str) -> None:
    with pytest.raises(ValueError, match="the README has no"):
        put_table(readme, "new")


# The whole comparison. A PZU customer asks; the closest text is Allianz's, then the statute's, then
# the answer in the PZU terms. PZU's customer sees the statute and PZU: the answer is second.
MODEL = EmbeddingModel("lab/fake", "r1", query_prefix="Q: ", passage_prefix="P: ")
TEXTS = {
    "allianz-ac": "Kradzież zgłoś w ciągu 48 godzin.",
    "oc-ustawa": "Umowa trwa 12 miesięcy.",
    "pzu-auto": ANSWER.text,
}
FAKE_VECTORS = {
    f"Q: {ITEM.question}": [1.0, 0.0],
    f"P: {TEXTS['allianz-ac']}": [1.0, 0.1],
    f"P: {TEXTS['oc-ustawa']}": [1.0, 0.5],
    f"P: {TEXTS['pzu-auto']}": [1.0, 0.9],
}


def source(doc_id: str, publisher: str, scope: str) -> Source:
    return Source.model_validate({
        "id": doc_id, "scope": scope, "publisher": publisher, "title": "T",
        "url": "https://example.com/x.pdf", "sha256": "0" * 64, "pages": 1,
    })  # fmt: skip


def words(text: str) -> int:
    return len(text.split())


def benchmark(documents: dict[str, str]) -> Benchmark:
    no_answer = GoldenItem(
        id="q002",
        lang="pl",
        kind="unanswerable",
        question="Ile kosztuje polisa?",
        answer="Nie wiem, przekażę sprawę konsultantowi.",
    )
    return Benchmark(
        sources=[
            source("oc-ustawa", "Sejm RP", "oc"),
            source("allianz-ac", "Allianz", "ac"),
            source("pzu-auto", "PZU", "ac"),
        ],
        documents={doc: [Block(text, is_heading=False, page=1)] for doc, text in documents.items()},
        items=[ITEM, no_answer],
    )


def test_a_question_searches_its_insurer_and_the_statute_with_the_models_prefixes(
    tmp_path: Path,
) -> None:
    def open_store(model: EmbeddingModel) -> VectorStore:
        # A text without its prefix is not in FAKE_VECTORS and fails here.
        return VectorStore(
            tmp_path / model.revision, lambda texts: [FAKE_VECTORS[t] for t in texts]
        )

    rows = list(compare(benchmark(TEXTS), [MODEL], 0, words, open_store))

    cells = "1.00 (1 of 1) | 0.50 | 0.63 | 1 of 1 | 0 of 0 | 0 of 0 | 1 of 1 | 1 of 1"
    assert rows == [
        f"| fake | by {cut} | 3 | {cells} |" for cut in ("size", "paragraph", "heading")
    ]


def test_the_overlap_reaches_the_chunkers(tmp_path: Path) -> None:
    def open_store(model: EmbeddingModel) -> VectorStore:
        return VectorStore(tmp_path / model.revision, lambda texts: [[1.0, 0.0] for _ in texts])

    def heavy(text: str) -> int:
        return 150 * words(text)  # three words fill a chunk of 450

    six_words = benchmark({"pzu-auto": "raz dwa trzy cztery pięć sześć"})
    chunks = {
        overlap: next(compare(six_words, [MODEL], overlap, heavy, open_store)).split(" | ")[2]
        for overlap in (0, 150)
    }
    assert chunks == {0: "2", 150: "3"}


def test_only_the_decided_overlap_writes_the_readme(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_compare(*_: object) -> Iterator[str]:
        yield "| new row |"

    readme = tmp_path / "README.md"
    before = f"{START}\n\nold\n\n{END}\n"
    readme.write_text(before)
    monkeypatch.setattr(module, "README", readme)
    monkeypatch.setattr(module, "load_benchmark", lambda: benchmark(TEXTS))
    monkeypatch.setattr(module, "token_counter", lambda: words)
    monkeypatch.setattr(module, "compare", fake_compare)

    assert main(["--overlap", "0"]) == 0
    assert readme.read_text() == before
    assert capsys.readouterr().out == "| new row |\n"

    assert main([]) == 0
    table = "\n".join([f"`make compare`, {date.today().isoformat()}:", "", *HEADER, "| new row |"])
    assert readme.read_text() == f"{START}\n\n{table}\n\n{END}\n"
