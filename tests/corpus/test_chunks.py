"""The three chunkers on the real documents. Needs `make corpus` first; the first run downloads the
tokenizer (17 MB)."""

import re
from itertools import pairwise

import pytest

from experiments.cut_quotes import goes_on
from konsultant_ai.answering.reply import cited
from konsultant_ai.answering.sentences import numbered
from konsultant_ai.evaluation.compare import holds_answer, load_benchmark
from konsultant_ai.evaluation.golden import GoldenItem, normalize
from konsultant_ai.retrieval.chunking import CHUNKERS, MAX_TOKENS, OVERLAP, chunks_to_index, cut
from konsultant_ai.retrieval.models import token_counter

pytestmark = pytest.mark.corpus


@pytest.mark.parametrize("name", CHUNKERS)
def test_chunks_fit_and_hold_the_quotes_whole(name: str) -> None:
    benchmark = load_benchmark()
    count = token_counter()

    chunks = cut(benchmark.documents, CHUNKERS[name], OVERLAP, count)

    assert max(count(chunk.text) for chunk in chunks) <= MAX_TOKENS
    answerable = [item for item in benchmark.items if item.kind == "answerable"]
    lost = {i.id for i in answerable if not any(holds_answer(i, chunk) for chunk in chunks)}
    assert lost == set()


def test_every_quote_has_its_page_in_the_index() -> None:
    benchmark = load_benchmark()
    chunks = chunks_to_index(benchmark.documents, token_counter())
    answerable = [item for item in benchmark.items if item.kind == "answerable"]

    def pages(item: GoldenItem) -> set[int]:
        # The same words can be on two pages, so a quote may have more than one.
        words = [re.escape(word) for word in normalize(item.quote or "").split()]
        quote = re.compile(r"\s+".join(words).replace('"', '[„”“"]'))
        found = [(c, quote.search(c.text)) for c in chunks if holds_answer(item, c)]
        return {chunk.page_at(place.start()) for chunk, place in found if place}

    assert {item.id: item.page for item in answerable if item.page not in pages(item)} == {}


def test_every_quote_that_can_be_given_is_one_piece_of_its_document() -> None:
    benchmark = load_benchmark()
    documents = benchmark.documents
    sources = {s.id: s.model_copy(update={"disputed": ()}) for s in benchmark.sources}
    whole = {name: " ".join(block.text for block in blocks) for name, blocks in documents.items()}
    chunks = chunks_to_index(documents, token_counter())
    quotes = [quote for c in chunks for n in numbered([c]) for quote in cited([n], [c], sources)]

    assert len(quotes) > len(chunks)
    assert [quote.text for quote in quotes if quote.text not in whole[quote.document]] == []


def test_the_limit_of_towing_and_the_condition_of_the_next_item_are_two_quotes() -> None:
    chunks = chunks_to_index(load_benchmark().documents, token_counter())
    limits = {s.text for s in numbered(chunks).values() if "nie dalej niż 1200 km" in s.text}

    assert limits
    assert [text for text in limits if not text.endswith("1200 km od miejsca zdarzenia,")] == []


def test_no_sentence_that_a_quote_can_be_goes_on_in_the_next_one() -> None:
    chunks = chunks_to_index(load_benchmark().documents, token_counter())

    apart = [
        right.text[:40]
        for chunk in chunks
        for left, right in pairwise(numbered([chunk]).values())
        if left.end > chunk.title and goes_on(left.text, right.text)
    ]

    assert apart == [
        "z dnia 29 maja 2026 r.",  # the text under the title of the act
        "w wartości netto plus 50% VAT, odszkodow",  # a row that the reader of tables broke off
        "ustalone uchwałą Zarządu Powszechnego Za",  # under the title of the terms
        "jakie są rodzaje świadczeń i ich limity",  # under a heading
    ]


def test_a_question_whose_quote_is_in_two_variants_names_one_of_them() -> None:
    benchmark = load_benchmark()
    chunks = chunks_to_index(benchmark.documents, token_counter())
    answerable = [item for item in benchmark.items if item.kind == "answerable"]

    variants = {i.id: {c.variant for c in chunks if holds_answer(i, c)} for i in answerable}

    assert {item_id: found for item_id, found in variants.items() if len(found) != 1} == {}


def test_every_chunk_of_the_allianz_variants_says_which_one_it_is_about() -> None:
    blocks = load_benchmark().documents["allianz-assistance"]
    start, end = (
        next(n for n, block in enumerate(blocks) if block.text.startswith(chapter))
        for chapter in ("§10.", "§13.")
    )

    chunks = CHUNKERS["heading"](blocks[start:end], MAX_TOKENS, OVERLAP, token_counter())

    assert len(chunks) > 30
    names = (
        "Wariant Assistance Podstawowy",
        "Wariant Assistance Standard",
        "Wariant Assistance Plus",
    )
    assert [chunk[:60] for chunk in chunks if not any(name in chunk for name in names)] == []


@pytest.mark.parametrize(
    ("document", "chapter", "subsection"),
    [
        ("allianz-ac", "§ 9. Zasady ustalania", "odszkodowań w przypadku Kradzieży Ubezpieczonego"),
        ("generali-assistance", "Rozdział 12 Świadczenia", "1. Holowanie pojazdu"),
        ("oc-ustawa", "Rozdział 10 Przepisy epizodyczne", "Rozdział 9 Zmiany"),
    ],
)
def test_a_chapter_title_does_not_name_a_subsection_or_another_chapter(
    document: str, chapter: str, subsection: str
) -> None:
    blocks = load_benchmark().documents[document]

    chunks = CHUNKERS["heading"](blocks, MAX_TOKENS, OVERLAP, token_counter())

    of_chapter = [chunk for chunk in chunks if chunk.startswith(chapter)]
    assert len(of_chapter) > 3
    assert sum(subsection in chunk[:250] for chunk in of_chapter[1:]) <= 1


def test_every_chunk_names_the_uniqa_variant_and_the_pzu_insurance_it_is_about() -> None:
    chunks = chunks_to_index(load_benchmark().documents, token_counter())
    uniqa = [c for c in chunks if c.document == "uniqa-assistance" and "Assistance § 3" in c.text]
    pzu = [c for c in chunks if c.document == "pzu-auto"]

    assert {chunk.variant for chunk in uniqa} == {
        "",
        "WARIANT PODSTAWOWY",
        "WARIANT KOMFORT EXTRA",
        "WARIANT PREMIUM EXTRA",
        "WARIANT VIP EXTRA",
    }
    assert sum(not chunk.variant for chunk in uniqa) == 1  # what all four have in common
    insurances = ("AC", "OCHRONA", "POMOC W DRODZE", "SZYBA", "NNW", "NNW MAX", "ZIELONA KARTA")
    named = {chunk.variant for chunk in pzu}
    assert [name for name in insurances if not any(name in variant for variant in named)] == []
    parts = [c.variant.split()[1] for c in pzu if c.variant]
    assert list(dict.fromkeys(parts)) == [
        "I",
        "II",
        "III",
        "IV",
        "V",
        "VI",
        "VII",
        "VIII",
        "IX",
        "X",
    ]
