"""What the answering model reads."""

from konsultant_ai.answering.prompt import messages
from konsultant_ai.retrieval.chunking import Chunk

PASSAGES = [
    Chunk("ac", "Pakiet obejmuje auto zastępcze. Dostaniesz je na 7 dni.", "Max", ((0, 9),)),
    Chunk("oc", "Masz 7 dni na zgłoszenie szkody.", "", ((0, 3),)),
]


def test_the_model_reads_a_number_before_every_sentence_and_the_variant_of_each_passage() -> None:
    _system, user = messages("Ile mam dni?", PASSAGES, {"ac": 'OWU "Auto"', "oc": "Ustawa"})
    assert user["content"] == (
        "<passages>\n"
        '<passage document="OWU &quot;Auto&quot;" variant="Max">\n'
        "[1] Pakiet obejmuje auto zastępcze.\n"
        "[2] Dostaniesz je na 7 dni.\n"
        "</passage>\n"
        '<passage document="Ustawa">\n'
        "[3] Masz 7 dni na zgłoszenie szkody.\n"
        "</passage>\n"
        "</passages>\n\n"
        "<question>Ile mam dni?</question>"
    )
