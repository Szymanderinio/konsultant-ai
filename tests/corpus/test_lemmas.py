"""The real Polish model. Needs `make lemma-model` and pytest with `--group lemmas`."""

import importlib.util

import pytest

from konsultant_ai.retrieval.lemmas import MODEL_FOLDER, MODELS, lemmatizer, search_words

pytestmark = [
    pytest.mark.corpus,
    pytest.mark.skipif(
        importlib.util.find_spec("spacy") is None or not (MODELS / MODEL_FOLDER).exists(),
        reason="run `make lemma-model`, then pytest with `--group lemmas`",
    ),
    # Warnings of spaCy and its dependencies, not of this project.
    pytest.mark.filterwarnings("default"),
]


def test_the_forms_a_customer_uses_meet_the_forms_of_the_terms() -> None:
    (question, terms) = search_words(
        ["Ukradli mi samochód. Co z umową?", "§ 13. Umowy na kradzież samochodu"], lemmatizer()
    )

    assert {"samochód", "umowa"} <= set(question) & set(terms)
    assert "§13" in terms
