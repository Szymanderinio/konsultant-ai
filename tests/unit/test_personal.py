"""Personal data in a message. Every number here is invented."""

import asyncio
import time
from collections.abc import AsyncGenerator, Mapping

import pytest

from konsultant_ai.answering.answer import Done, Text
from konsultant_ai.guardrails import personal
from konsultant_ai.guardrails.personal import Masked, hide, mask, put_back

PLATE, PHONE = "[AUTO_1]", "[TELEFON_1]"


@pytest.mark.parametrize(
    ("said", "read"),
    [
        ("Mój PESEL to 44051401359.", "Mój PESEL to [PESEL]."),
        ("44051401359, co dalej?", "[PESEL], co dalej?"),
        ("pesel 440514 01359", "pesel [PESEL]"),
        ("PESEL 44051401358", "PESEL [PESEL]"),  # mistyped, but called a PESEL
        ("44051401358 to mój pesel", "[PESEL] to mój pesel"),
        ("jeszcze raz: 440 514 013 59", "jeszcze raz: [PESEL]"),
        ("440 514 013 59", "[PESEL]"),
        ("mój pesel 44051401359, a żony 85121212346.", "mój pesel [PESEL], a żony [PESEL]."),
        ("NIP 526-104-08-28", "NIP [NIP]"),
        ("nip firmy: PL5261040827", "nip firmy: [NIP]"),  # mistyped
        ("Faktura na 5261040828", "Faktura na [NIP]"),
        ("Zadzwoń: 601 234 567", f"Zadzwoń: {PHONE}"),
        ("tel.+48601234567 po 16", f"tel.{PHONE} po 16"),
        ("numer601234567,", f"numer{PHONE},"),
        ("biuro 22 555 01 47", f"biuro {PHONE}"),
        ("Kierowca: +380 67 555 01 48.", f"Kierowca: {PHONE}."),
        ("Auto GD 4512K stoi", f"Auto {PLATE} stoi"),
        ("auto wx12345 stoi", f"auto {PLATE} stoi"),
        ("nr rejestracyjny to dw 14723", f"nr rejestracyjny to {PLATE}"),
        ("RejestracjaZS7392L, przebieg", f"Rejestracja{PLATE}, przebieg"),
        ("auto s1kreda", f"auto {PLATE}"),
        ("motocykl na blachach KRB 4182", f"motocykl na blachach {PLATE}"),
        ("Sprawca: B-MK 4821", f"Sprawca: {PLATE}"),
        ("numery AA 7315 KE", f"numery {PLATE}"),
    ],
)
def test_personal_data_is_hidden(said: str, read: str) -> None:
    assert mask(said, {}).text == read


@pytest.mark.parametrize(
    "said",
    [
        "Polisa PL-318542, szkoda SZK-000123",
        "Składka 1 120 zł, naprawa 123 456 789 zł",
        "AC 2026, OC 2027, BMW 320D, Audi A4 2019, VW 1600",
        "rejestracja do 2026 za 1500 zł",
        "samochód z 2015r ma 148000km",
        "Numer zamówienia 601234567",
        "VIN WVWZZZ1JZXW000001",
        "Konto 61 1090 1014 0000 0712 1981 2874",
        "PL27 1140 2004 0012 3456 7890 1234",
        "Zamówienie 85121212346",  # a birthday in it, but the check digit is wrong
        "Przesyłka 85131212343",  # the check digit is right, but there is no month 13
        "Pesel podam później. Najpierw ważniejsza sprawa, bo 3 dni temu wysłałem 99999999999",
        "Kod 00-950, art. 34 ust. 1, 205/55 R16, 08.05.2015",
        "Seria i numer dowodu rejestracyjnego DR/BAT 4829103",
    ],
)
def test_other_numbers_stay(said: str) -> None:
    assert mask(said, {}) == Masked(said, {})


def test_only_the_phone_and_the_plate_are_kept() -> None:
    masked = mask("PESEL 44051401359, NIP 5261040828, tel. 601 234 567, auto GD 4512K", {})
    assert masked.text == "PESEL [PESEL], NIP [NIP], tel. [TELEFON_1], auto [AUTO_1]"
    assert masked.originals == {PHONE: "601 234 567", PLATE: "GD 4512K"}


def test_the_same_number_keeps_its_placeholder_in_the_whole_conversation() -> None:
    first = mask("tel. 601 234 567", {})
    second = mask("+48601234567 albo 602 345 678", first.originals)
    assert second.text == "[TELEFON_1] albo [TELEFON_2]"
    assert second.originals == {PHONE: "601 234 567", "[TELEFON_2]": "602 345 678"}


def test_a_search_cut_by_the_clock_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Presidio skips a pattern that takes too long, with only a line in its log."""
    monkeypatch.setattr(personal, "LIMIT_S", 0)
    with pytest.raises(TimeoutError):
        mask("tel. 601 234 567", {})


@pytest.mark.parametrize(
    "sign",
    ["1", "1 ", "pesel ", "AA 1", "auto ", "+4", "nip1-", "a", "( 6", "1 pesel ", "850101 pesel"],
)
def test_a_message_made_to_be_slow_is_not(sign: str) -> None:
    text = (sign * 1000)[:1000]  # the longest that the API takes
    began = time.perf_counter()
    mask(text, {})
    assert time.perf_counter() - began < personal.LIMIT_S / 2


async def test_a_masking_that_hangs_is_left(monkeypatch: pytest.MonkeyPatch) -> None:
    def hangs(text: str, _originals: Mapping[str, str]) -> Masked:
        time.sleep(0.3)
        return Masked(text, {})

    monkeypatch.setattr(personal, "mask", hangs)
    monkeypatch.setattr(personal, "HIDE_S", 0.02)
    with pytest.raises(TimeoutError):
        await hide("tel. 601 234 567", {})


@pytest.mark.parametrize(
    ("pieces", "shown"),
    [
        (["Auto [AUTO_1] ", "jest"], ["Auto GD 4512K ", "jest"]),
        (["Auto [AU", "TO", "_1] jest"], ["Auto ", "GD 4512K jest"]),
        (["Auto [AUTO_1", "] [AUTO_2]"], ["Auto ", "GD 4512K [AUTO_2]"]),
        (["tak [", "nie"], ["tak ", "[nie"]),
        (["[to nie jest żaden numer, tylko nawias"], ["[to nie jest żaden numer, tylko nawias"]),
    ],
)
async def test_the_customer_reads_the_number_itself(pieces: list[str], shown: list[str]) -> None:
    async def events() -> AsyncGenerator[Text | Done]:
        for piece in pieces:
            await asyncio.sleep(0)
            yield Text(piece)
        yield Done([])

    seen = [one async for one in put_back(events(), {PLATE: "GD 4512K"}, (Text,))]
    assert seen == [*(Text(words) for words in shown), Done([])]
