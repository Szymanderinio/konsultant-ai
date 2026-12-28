"""The real Polish model. Run with `make test-corpus`: without spaCy or the model it fails."""

import pytest

from konsultant_ai.retrieval.lemmas import lemmatizer, search_words

pytestmark = [
    pytest.mark.corpus,
    pytest.mark.timeout(120),  # the first import of spaCy after an install took 24 s
    # Warnings of spaCy and its dependencies, not of this project.
    pytest.mark.filterwarnings("default"),
]


def test_the_forms_a_customer_uses_meet_the_forms_of_the_terms() -> None:
    (question, terms) = search_words(
        ["Ukradli mi samochód. Co z umową?", "§ 13. UMOWY NA KRADZIEŻ SAMOCHODU"], lemmatizer()
    )

    assert {"samochód", "umowa"} <= set(question) & set(terms)
    assert search_words(["umowy", "umowie"], lemmatizer()) == [["umowa"], ["umowa"]]
    assert search_words(["art. ustawy"], lemmatizer()) == [["artykuł", "ustawa"]]
    assert "§13" in terms
    assert "art33" in search_words(["zgodnie z art. 33 ustawy"], lemmatizer())[0]
