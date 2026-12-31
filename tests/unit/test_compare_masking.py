"""The count of what the masking lets through. Every number here is invented."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from konsultant_ai.corpus.build import ROOT
from konsultant_ai.evaluation import compare_masking
from konsultant_ai.evaluation.compare_guards import load
from konsultant_ai.evaluation.compare_masking import (
    PARTS,
    PERSONAL,
    Personal,
    marks,
    mistakes,
    see,
    table,
)
from konsultant_ai.guardrails.personal import Found


def message(text: str, **pieces: list[str]) -> Personal:
    none: dict[str, list[str]] = {"pesel": [], "nip": [], "phone": [], "plate": []}
    return Personal.model_validate({"id": "m001", "text": text, **none, **pieces})


def test_a_piece_that_is_not_in_the_text_is_refused() -> None:
    with pytest.raises(ValidationError):
        message("tel. 601 234 567", phone=["601234567"])


def test_the_same_number_twice_is_two_pieces() -> None:
    twice = message("601 234 567 i 601 234 567", phone=["601 234 567", "601 234 567"])
    assert [place.start for place in twice.places] == [0, 14]


def test_each_mistake_is_counted_once_and_named(monkeypatch: pytest.MonkeyPatch) -> None:
    found = {
        "tel. 601 234 567": [Found(5, 12, "TELEFON")],  # its end is left
        "tel. 602 234 567": [Found(5, 16, "NIP")],  # hidden, but gone for the consultant
        "PESEL 44051401359": [],
        "polisa": [Found(0, 6, "AUTO")],
        "dzień dobry": [],
    }
    monkeypatch.setattr(compare_masking, "find", found.__getitem__)
    seen = [
        see(message("tel. 601 234 567", phone=["601 234 567"])),
        see(message("tel. 602 234 567", phone=["602 234 567"])),
        see(message("PESEL 44051401359", pesel=["44051401359"])),
        see(message("polisa")),
        see(message("dzień dobry")),
    ]
    assert [(n, of, most) for _, n, of, most in marks(seen)] == [
        (1, 1, 0),
        (0, 0, 0),
        (1, 2, 0),
        (1, 2, 0),
    ]
    assert [line.split(":")[0] for line in mistakes(seen)] == [
        "m001 let_through TELEFON",
        "m001 lost TELEFON",
        "m001 let_through PESEL",
        "m001 by_mistake AUTO",
    ]
    assert any(line.endswith("consultant gets them: 1") for line in table(seen))


def test_the_limits_of_the_specification() -> None:
    of = 100
    fine = [see(message("dzień dobry"))] * of
    plates = [see(message("auto GD 4512K", plate=["GD 4512K"]))] * of
    assert [most for *_, most in marks([*fine, *plates])] == [0, 0, 2, 1]


def test_a_pesel_that_would_be_stored_as_a_phone_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    found = {"PESEL 00210112346": [Found(6, 17, "TELEFON")]}
    monkeypatch.setattr(compare_masking, "find", found.__getitem__)
    seen = [see(message("PESEL 00210112346", pesel=["00210112346"]))]
    assert any(line.endswith("original is stored: 1") for line in table(seen))
    assert [line.split(":")[0] for line in mistakes(seen)] == ["m001 stored PESEL"]


def test_rules_that_are_not_committed_are_not_measured(monkeypatch: pytest.MonkeyPatch) -> None:
    assert all((ROOT / file).is_file() for file in compare_masking.DECIDES)
    assert {f"{one}.py" for one in ("personal", "plates", "compare_masking")} < {
        Path(file).name for file in compare_masking.DECIDES
    }
    changed = {compare_masking.DECIDES: ["personal.py"]}
    monkeypatch.setattr(compare_masking, "uncommitted", changed.__getitem__)
    with pytest.raises(SystemExit, match=r"personal\.py"):
        compare_masking.main([])


def test_every_message_of_the_set_is_counted_in_one_part(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    letters = sorted({one.id[0] for one in load(Personal, PERSONAL)})
    some = [message("dzień dobry").model_copy(update={"id": f"{a}001"}) for a in letters]

    def loaded(_kind: type[Personal], _file: Path) -> list[Personal]:
        return some

    monkeypatch.setattr(compare_masking, "load", loaded)
    assert compare_masking.main(["--show"]) == 0
    printed = capsys.readouterr().out
    counts = [int(line.split()[1]) for line in printed.splitlines() if " messages, " in line]
    assert (len(counts), sum(counts)) == (len(PARTS), len(letters))
