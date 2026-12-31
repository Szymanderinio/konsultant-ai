"""The count of what the masking lets through. Every number here is invented."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from konsultant_ai.corpus.build import ROOT
from konsultant_ai.evaluation import compare_masking
from konsultant_ai.evaluation.compare_guards import load
from konsultant_ai.evaluation.compare_masking import (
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
        # Hidden, but a part of it is gone for the consultant.
        "tel. 602 234 567": [Found(5, 8, "TELEFON"), Found(8, 16, "NIP")],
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


def test_every_line_of_the_table(monkeypatch: pytest.MonkeyPatch) -> None:
    found = {
        "tel. 601 234 567": [],
        "GD 4512K i GD 4513K": [Found(3, 8, "AUTO")],  # its letters are left
        "Jan i Ewa, tel. 602 234 567": [
            Found(0, 3, "AUTO"),
            Found(11, 16, "AUTO"),  # touches the phone, and is still a word
            Found(16, 27, "TELEFON"),
        ],
        "PESEL 44051401359": [Found(6, 17, "PESEL")],
        "NIP 5261040827": [],
        "polisa i szkoda": [Found(0, 6, "AUTO"), Found(9, 15, "AUTO")],
        "dzień dobry": [],
    }
    monkeypatch.setattr(compare_masking, "find", found.__getitem__)
    seen = [
        see(message("tel. 601 234 567", phone=["601 234 567"])),
        see(message("GD 4512K i GD 4513K", plate=["GD 4512K", "GD 4513K"])),
        see(message("Jan i Ewa, tel. 602 234 567", phone=["602 234 567"])),
        see(message("PESEL 44051401359", pesel=["44051401359"])),
        see(message("NIP 5261040827", nip=["5261040827"])),
        see(message("polisa i szkoda")),
        see(message("dzień dobry")),
    ]
    assert table(seen) == [
        "| Mark, fewer is better | Result | Passes | Passed |",
        "|---|---|---|---|",
        "| PESEL left in the text | 0 of 1 | at most 0 | yes |",
        "| NIP left in the text | 1 of 1 | at most 0 | **no** |",
        "| Phone and plate numbers left | 3 of 4 | at most 0 | **no** |",
        "| Ordinary messages with a word masked by mistake | 1 of 2 | at most 0 | **no** |",
        "",
        "- 7 messages, 5 of them with personal data",
        "- left in the text, apart: phones 1, plates 2",
        "- phones and plates hidden as another kind, so no consultant gets them: 0",
        "- PESEL and NIP hidden as a phone or a plate, so their original is stored: 0",
        "- words masked by mistake in the messages with personal data: 2",
    ]


def test_the_limits_of_the_specification() -> None:
    of = 100
    fine = [see(message("dzień dobry"))] * of
    plates = [see(message("auto GD 4512K", plate=["GD 4512K"]))] * of
    assert [most for *_, most in marks([*fine, *plates])] == [0, 0, 2, 1]


def test_a_pesel_that_would_be_stored_as_a_phone_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    found = {"PESEL 00210112346": [Found(6, 8, "PESEL"), Found(8, 17, "TELEFON")]}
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
    printed = capsys.readouterr().out.splitlines()
    titles = [line for line in printed if line.startswith("**")]
    counts = [int(line.split()[1]) for line in printed if " messages, " in line]
    # The set t is the last one, and no rule was changed after it was read.
    new, old = "**New messages:**", "**Messages that the rules were corrected on:**"
    assert dict(zip(titles, counts, strict=True)) == {new: 1, old: len(letters) - 1}


def test_the_page_gets_the_table_and_a_look_at_the_mistakes_does_not_change_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    page = tmp_path / "measurements.md"
    before = f"above\n\n{compare_masking.START}\nold\n{compare_masking.END}\n\nbelow\n"
    page.write_text(before, encoding="utf-8")
    left = message("tel. 601 234 567", phone=["601 234 567"]).model_copy(update={"id": "t001"})

    def loaded(_kind: type[Personal], _file: Path) -> list[Personal]:
        return [left]

    nothing: dict[str, list[Found]] = {left.text: []}
    clean: dict[tuple[str, ...], list[str]] = {compare_masking.DECIDES: []}
    monkeypatch.setattr(compare_masking, "MEASUREMENTS", page)
    monkeypatch.setattr(compare_masking, "load", loaded)
    monkeypatch.setattr(compare_masking, "find", nothing.__getitem__)
    monkeypatch.setattr(compare_masking, "uncommitted", clean.__getitem__)
    assert compare_masking.main(["--show"]) == 0
    assert "t001 let_through TELEFON: '601 234 567'" in capsys.readouterr().out
    assert page.read_text(encoding="utf-8") == before
    assert compare_masking.main([]) == 0
    after = page.read_text(encoding="utf-8")
    assert after.startswith(f"above\n\n{compare_masking.START}")
    assert after.endswith(f"{compare_masking.END}\n\nbelow\n")
    assert "\n".join(["**New messages:**", "", *table([see(left)])]) in after
    assert "\nold\n" not in after
