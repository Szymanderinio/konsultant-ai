"""The drafting plan matches the M1 counts, and drafts become golden items unchanged."""

from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.draft import PLAN, UNANSWERABLE, DraftItem, cost_usd, to_golden
from konsultant_ai.evaluation.golden import REQUIRED_COUNTS


def test_the_plan_drafts_every_source_and_exactly_the_m1_counts() -> None:
    assert set(PLAN) == {s.id for s in load_sources(SOURCES)}
    assert sum(pl for pl, _ in PLAN.values()) == REQUIRED_COUNTS[("pl", "answerable")]
    assert sum(en for _, en in PLAN.values()) == REQUIRED_COUNTS[("en", "answerable")]
    assert REQUIRED_COUNTS[("pl", "unanswerable")] == UNANSWERABLE


def test_a_draft_becomes_a_golden_item_with_a_numbered_id() -> None:
    draft = DraftItem(
        document="allianz-ac",
        lang="pl",
        kind="answerable",
        question="Czy AC obejmuje szkodę na parkingu?",
        page=3,
        quote="Odpowiedzialność obejmuje szkody powstałe podczas postoju.",
        answer="Tak, szkody podczas postoju są objęte.",
        topic="zakres",
        note="",
    )

    item = to_golden(draft, 7)

    assert (item.id, item.document, item.page, item.quote) == (
        "q007",
        "allianz-ac",
        3,
        "Odpowiedzialność obejmuje szkody powstałe podczas postoju.",
    )


def test_cost_is_priced_per_million_tokens() -> None:
    assert cost_usd(1_000_000, 100_000) == 2.0 + 1.0
