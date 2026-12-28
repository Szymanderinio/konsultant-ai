"""What the answering model reads."""

from konsultant_ai.answering.prompt import messages
from konsultant_ai.retrieval.chunking import Chunk

PASSAGES = [
    Chunk("ac", "Pakiet obejmuje auto zastępcze.", "Max", ((0, 9),)),
    Chunk("oc", "Masz 7 dni.", "", ((0, 3),)),
]


def test_the_model_reads_the_number_the_document_and_the_variant_of_each_passage() -> None:
    _system, user = messages("Ile mam dni?", PASSAGES, {"ac": 'OWU "Auto"', "oc": "Ustawa"})
    assert user["content"] == (
        "<passages>\n"
        '<passage number="1" document="OWU &quot;Auto&quot;" variant="Max">\n'
        "Pakiet obejmuje auto zastępcze.\n"
        "</passage>\n"
        '<passage number="2" document="Ustawa">\n'
        "Masz 7 dni.\n"
        "</passage>\n"
        "</passages>\n\n"
        "<question>Ile mam dni?</question>"
    )
