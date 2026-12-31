"""Personal data in a message. Every number here is invented."""

import asyncio
import random
import time
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing

import pytest
from presidio_analyzer import pattern_recognizer

from konsultant_ai.agent.events import Said
from konsultant_ai.answering.answer import Done, Text
from konsultant_ai.guardrails import personal
from konsultant_ai.guardrails.personal import Masked, hide, mask, put_back
from konsultant_ai.guardrails.plates import DISTRICTS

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
        (
            "pesele do dopisania, dwóch kierowców: 87721162439, 440514 01358",
            "pesele do dopisania, dwóch kierowców: [PESEL], [PESEL]",
        ),  # both mistyped
        ("mój PESEL 440514 01359, żony 641112 11649", "mój PESEL [PESEL], żony [PESEL]"),
        (
            "pesel brata jest potrzebny do czego? 440 514 01358",
            "pesel brata jest potrzebny do czego? [PESEL]",
        ),
        ("00210112344", "[PESEL]"),  # born in 2000: not the 00 of a call abroad
        ("pesel podam potem, tel. +48 601 234 567", f"pesel podam potem, tel. {PHONE}"),
        ("NIP 526-104-08-28", "NIP [NIP]"),
        ("nip firmy: PL5261040827", "nip firmy: [NIP]"),  # mistyped
        ("5261040827 to mój nip", "[NIP] to mój nip"),  # mistyped, before its name
        ("Faktura na 5261040828", "Faktura na [NIP]"),
        ("Zadzwoń: 601 234 567", f"Zadzwoń: {PHONE}"),
        ("tel.+48601234567 po 16", f"tel.{PHONE} po 16"),
        ("numer601234567,", f"numer{PHONE},"),
        ("biuro 22 555 01 47", f"biuro {PHONE}"),
        ("tel22 555 01 47", f"tel{PHONE}"),
        ("Kierowca: +380 67 555 01 48.", f"Kierowca: {PHONE}."),
        ("Auto GD 4512K stoi", f"Auto {PLATE} stoi"),
        ("auto wx12345 stoi", f"auto {PLATE} stoi"),
        ("nr rejestracyjny to dw 14723", f"nr rejestracyjny to {PLATE}"),
        ("RejestracjaZS7392L, przebieg", f"Rejestracja{PLATE}, przebieg"),
        ("auto s1kreda", f"auto {PLATE}"),
        ("motocykl na blachach KRB 4182", f"motocykl na blachach {PLATE}"),
        ("Sprawca: B-MK 4821", f"Sprawca: {PLATE}"),
        ("numery AA 7315 KE", f"numery {PLATE}"),
        ("numery po 6ua14", f"numery {PLATE}"),
        ("moje po 7k123 stoi", f"moje {PLATE} stoi"),  # Poznań, and a word too
        ("we 5k902", PLATE),
        ("auto GD\u00a04512K, GD  4513K", f"auto {PLATE}, [AUTO_2]"),
        ("pomyłka w kodzie: GB 4512K", f"pomyłka w kodzie: {PLATE}"),  # there is no GB
        ("PESEL 440514\u00a001359", "PESEL [PESEL]"),  # copied from a page
        ("PESEL 440514  01359", "PESEL [PESEL]"),
        ("PESEL 440514\n01359", "PESEL [PESEL]"),
        ("440514.01359 albo 440514/01359", "[PESEL] albo [PESEL]"),
        ("NIP 526\u2013104\u201308\u201328", "NIP [NIP]"),
        ("firma 526.104.08.28", "firma [NIP]"),
        (
            "Mój pesel podaję jeszcze raz w wiadomości: 00210112346",
            "Mój pesel podaję jeszcze raz w wiadomości: [PESEL]",
        ),
        ("tel 601 234 567 złożyłem wczoraj wniosek", f"tel {PHONE} złożyłem wczoraj wniosek"),
        ("601 234 567 europejska pomoc", f"{PHONE} europejska pomoc"),
        ("Zleceniodawca: 601234567", f"Zleceniodawca: {PHONE}"),
        ("kontakt jest na fakturze 601 234 567", f"kontakt jest na fakturze {PHONE}"),
        ("Jan Kowalski 440514 01359 601 234 567", f"Jan Kowalski [PESEL] {PHONE}"),
        ("ul. Długa 5 440514 01359", "ul. Długa 5 [PESEL]"),
        ("polisa PL-123456 440 514 013 59", "polisa PL-123456 [PESEL]"),
        ("PL 440514 01359", "PL [PESEL]"),
        ("tel. 48601234567, PESEL 44051401359", f"tel. {PHONE}, PESEL [PESEL]"),
        ("pesel podam, tel. 48 601 234 567", f"pesel podam, tel. {PHONE}"),
        ("48601234567 to nie pesel", f"{PHONE} to nie pesel"),
        (
            "pesel podam w osobnej wiadomości, na razie numer 48601234567",
            f"pesel podam w osobnej wiadomości, na razie numer {PHONE}",
        ),
        (
            "pesel podam w osobnej wiadomości, tel. 48 12 211 23 45",  # Cracow, and a birthday
            f"pesel podam w osobnej wiadomości, tel. {PHONE}",
        ),
        ("tel 48 22 555 01 47", f"tel {PHONE}"),
        ("tel. 0 22 555 01 47", f"tel. {PHONE}"),
        ("tel. do odbioru paczki 601234567", f"tel. do odbioru paczki {PHONE}"),
        ("tel. 601 234\n567", f"tel. {PHONE}"),
        ("sprawca po12345 uciekł", f"sprawca {PLATE} uciekł"),
        ("sprawca we1234a", f"sprawca {PLATE}"),
        ("nr rej. po 12345", f"nr rej. {PLATE}"),
        ("uciekł, kn 13424, niebieski", f"uciekł, {PLATE}, niebieski"),
        ("sprawca kn 13424 odjechał", f"sprawca {PLATE} odjechał"),
        ("tel. 666 361 530\n4500 zł\nNIP 526-104-08-28", f"tel. {PHONE}\n4500 zł\nNIP [NIP]"),
        ("(85) 578-12-94 526-104-08-28", f"{PHONE} [NIP]"),
        ("58 246 07 86 4500 zł", f"{PHONE} 4500 zł"),
        ("telefon 42 341 39 19 526-10-40-828", f"telefon {PHONE} [NIP]"),
        ("z 12.05.2024 +48 85 792 07 42", f"z 12.05.2024 {PHONE}"),
        ("+48501669839 14 603 20 10", f"{PHONE} [TELEFON_2]"),
        ("nr tel 608 941 778 4500 zł. nip 5261040828", f"nr tel {PHONE} 4500 zł. nip [NIP]"),
        ("ul. Długa 5 526 104 08 28", "ul. Długa 5 [NIP]"),
        ("rejestracja SJZFN58 735 78 76 98", f"rejestracja {PLATE} {PHONE}"),
        ("539 047 303 44 05 14 01359", f"{PHONE} [PESEL]"),
        ("nip 526-104-08-28\n736-755-959 pesel podam", f"nip [NIP]\n{PHONE} pesel podam"),
        ("tel. 32 6853171 4500 zł", f"tel. {PHONE} 4500 zł"),
        ("auto FKR 5E22\n511-093-758 pesel podam", f"auto {PLATE}\n{PHONE} pesel podam"),
        ("+48 81 541 39 34 44 05 14 01359", f"{PHONE} [PESEL]"),
        ("numer rejestracyjny: ok 12345", f"numer rejestracyjny: {PLATE}"),
        ("Rejestracja szkody. Auto: SZ K1234", f"Rejestracja szkody. Auto: {PLATE}"),
        ("REJESTRACJA AB12 CDE", f"REJESTRACJA {PLATE}"),
        ("sprawca z Anglii, AB12 CDE", f"sprawca z Anglii, {PLATE}"),
        ("PESEL 440514\u221201359", "PESEL [PESEL]"),
        ("440514\n01359", "[PESEL]"),
        ("PESEL 440514\n01358", "PESEL [PESEL]"),  # mistyped, in two lines
        ("ul. Długa 5 44 05 14 01359", "ul. Długa 5 [PESEL]"),
        ("+48 510 201 234 51 osób", f"{PHONE} 51 osób"),  # a PESEL without the +48
        ("0048 539 466 567 14 603 20 10", f"{PHONE} [TELEFON_2]"),
        ("PL 526 104 08 28, faktura", "[NIP], faktura"),
        ("PL 526 104 08 28 601 234 567", f"[NIP] {PHONE}"),
        ("526 781 23 44 00-950 Warszawa", "[NIP] 00-950 Warszawa"),  # a mobile phone inside
        ("tel 48225550147", f"tel {PHONE}"),
        ("KRAP512 601 234 567", f"{PLATE} {PHONE}"),
        ("pesel 4405140135", "pesel [PESEL]"),  # a digit is missing
        ("PESEL: 440514013599", "PESEL: [PESEL]"),  # one too many
        ("mój pesel to 440514 0135", "mój pesel to [PESEL]"),
        ("nip firmy 526104082", "nip firmy [NIP]"),
        ("NIP: 52610408288", "NIP: [NIP]"),
        ("mam lat 68 605 12 44 81", f"mam lat 68 {PHONE}"),
        ("kom. 0601-234-567", f"kom. {PHONE}"),
        ("tel. 012/421-55-60", f"tel. {PHONE}"),
        ("dzwońcie 5 1 2 3 3 4 5 5 6", f"dzwońcie {PHONE}"),
        ("tel. 6012345678", f"tel. {PHONE}"),
        ("sprawca \u0410\u0410 4512 \u0412\u0421", f"sprawca {PLATE}"),  # Cyrillic letters
        ("sprawca KR 45 120, uciekł", f"sprawca {PLATE}, uciekł"),
        ("kia ceed po 4512k", f"kia ceed {PLATE}"),
        ("wjechał we mnie FG-482-KL", f"wjechał we mnie {PLATE}"),
        ("moja tablica to W1 KASIA", f"moja tablica to {PLATE}"),
        ("na rejestracji S5 GRZES, czarny", f"na rejestracji {PLATE}, czarny"),
        ("czarny golf S5 GRZES", f"czarny golf {PLATE}"),
        ("nip 299-007-13-64 663749064", f"nip [NIP] {PHONE}"),  # 00 inside is not abroad
        ("NIP w załączniku. Kontakt: 089 564 32 39", f"NIP w załączniku. Kontakt: {PHONE}"),
        ("pesel wyślę sms z 48720104448", f"pesel wyślę sms z {PHONE}"),
        ("od 2024 +49 171 5530987", f"od 2024 {PHONE}"),
        ("kontakt601234567", f"kontakt{PHONE}"),
        ("sprawca KR 451 20, uciekł", f"sprawca {PLATE}, uciekł"),
        ("rejestracja ZGL 123 A", f"rejestracja {PLATE}"),
        ("kontakt 0693097100", f"kontakt {PHONE}"),  # a chance NIP, but no NIP begins with 0
        ("dzwonić pod 043 401 94 18", f"dzwonić pod {PHONE}"),
        ("moj numer 380 67 607 38 64", f"moj numer {PHONE}"),
        ("tel. 00 380 67 8869625", f"tel. {PHONE}"),
        ("rejestracja DW 4512 K", f"rejestracja {PLATE}"),
        ("moje auto GA 259 LX stoi", f"moje auto {PLATE} stoi"),
        ("sprawca B MR 2094 uciekł", f"sprawca {PLATE} uciekł"),
        ("nr rej. hh-py 8093", f"nr rej. {PLATE}"),
        ("tablice AB 123 CD, Włoch", f"tablice {PLATE}, Włoch"),
        ("ciężarówka, nr rej. CJ 25 XYB", f"ciężarówka, nr rej. {PLATE}"),
        ("rejestracja ai5242mx", f"rejestracja {PLATE}"),
        ("sprawca KRB 4182 odjechał", f"sprawca {PLATE} odjechał"),
    ],
)
def test_personal_data_is_hidden(said: str, read: str) -> None:
    assert mask(said, {}).text == read


@pytest.mark.parametrize(
    "said",
    [
        "Polisa PL-318542, szkoda SZK-000123",
        "Polisa PL-640323, szkoda SZK-642959",  # 64 and four digits was a pager once
        "vin ZN3NHD9U502755590, nadwozie 4ycgbdh9188340350",  # a phone and a NIP inside
        "konto PL 19 3980 7213 5957 6649 1743 8952",  # a NIP inside
        "Opel i30 2021 1598 cm3",  # digits of a NIP
        "Mercedes GLC 220 2022 1.6, dopłata 640925",
        "Mazda CX-5 2011 1598 cm3, a pesel podam potem",
        "po 100 km, po 2 dni, po 250zl, wymiana opon po 15000 km",
        "Składka 1 120 zł, naprawa 123 456 789 zł",
        "AC 2026, OC 2027, BMW 320D, Audi A4 2019, VW 1600",
        "rejestracja do 2026 za 1500 zł",
        "samochód z 2015r ma 148000km",
        "Numer zamówienia 601234567",
        "VIN WVWZZZ1JZXW000001",
        "Konto 61 1090 1014 0000 0712 1981 2874",
        "PL27 1140 2004 0012 3456 7890 1234",
        "Zamówienie 85121212346",  # a birthday in it, but the check digit is wrong
        "Przesyłka 85131212346",  # the check digit is right, but there is no month 13
        "Szkoda 12.05.2024 500 zł, 2024-05-12 500 zł, 12-05-2024 504 zł",
        "pesel podam 12.05.2024 100 razy, nip 10.12.2026 15:00",
        "Mam auto od 2015 roku, a to drugie auto po 2015",
        "Kupiłem auto za 45000 zł, auto po 45000 zł, samochód do 3500 kg, auto ma 1500 cm",
        "SZKODA NA 12000 ZL, AUTO OD 2015 ROKU, AUTO PO 2015 ROKU, PO 15000 KM",
        "kod ZIMA15, paczkomat WAW204M albo KRA05M",
        "zapłaciłem 601 234 567 złotych, 601 234 567 euro, 601234567 tys. zł",
        "nr zamówienia: 601 234 567, zamówienie nr 601 234 568",
        "500 lub 12000 zł, po 2x500, po 125m od domu, po 1200w",
        "Kod 00-950, art. 34 ust. 1, 205/55 R16, 08.05.2015",
        "Seria i numer dowodu rejestracyjnego DR/BAT 4829103",
        "rejestracja szkody, polisa PL123456, wcześniej PL 123457",
        "rejestracja szkody SZK000123 i szk 000124",
        "rejestracja auta SZK000123, rejestracja, polisa PL123456",
        "rejestracja szkody REF 48213, rejestracja XC60 12.05.2024, rejestracja Q5 12 maja",
        "blacharz mówi: Golf MK7 2019, blacharz MK7 2019",
        "Audi A4 TDI z 2012, Skoda 2.0 TDI 150KM 2019, Seat 1.5 TSI 150KM 2020",
        "Honda CR-V 2012, Toyota C-HR 2020, Honda HR-V 2016",
        "Golf R32, Volvo S6 T6AWD, Peugeot E2 GTLINE",
        "ul. Lipowa 12/34 00-950 Warszawa, ul. Długa 512 34-567 Kraków",
        "DLACZEGO OC 2100 ZL?",
        "STOJE NA A4 KOLO OPOLA, NA S8 PRZY ZJEZDZIE",
        "AUTO MA 85000 PRZEBIEGU",
        "przebieg 85000 2015 rok, przebieg 60123 2015",
        "nr zam. 601234567, nr klienta 512334556, nr zgłoszenia 601 234 567, ref nr 512334556",
        "REGON 512-334-556, regon firmy 512 334 556",
        "stoję tu: 52.2296756, 21.0122287",
        "KRS 0000195127, KRS 0000207853",
        "VW PASSAT B8 2005 3.6 HDI 195KW, MEGANE 3 GDI 250HP",
        "HYUNDAI IX35 ROK 2017",
        "zam. 601234567, ID klienta 614423688",
        "polisa_957854677.pdf w załączniku",
        "auto MG ZS 2020, auto VW ID 3, auto VW UP 2015, sprawca w BMW M 3",
        "auto BMW M 340, sprawca w KIA EV 600",
        "ZA OC 2100 TO DUZO, PO 1200 MA BYC, TO 2100 OC I AC",
        "Audi A4 AVANT 2012",
        "wpłata DW 12 345 678",
        "kod 3001234569",  # the check digit is right, but no NIP has 00 there
        "PROSZĘ O REJESTRACJĘ SZKODY Z 12.05.2024",
        "REJESTRACJA AUTA Z 2015 ROKU, REJESTRACJA DO 14 DNI, REJESTRACJA W 2026",
        "BLACHARZ CHCE 4500 ZŁ, a tablice kosztują 180 zł",
        "naprawa blacharska BMW E90, rejestracja BMW 320D",
        "rejestracja auta po 15000 km, rejestracja auta po 15000",
        "po125m od domu, po250zl, po2x500",
        "regon firmy 220657190",
        "bilet parkingowy 0097127998",
        "dokument WZ 12345, faktura FV 12345, klient ID 12345",
        "vw 12345 km, stary vw 1234a",
        "str 12345, poz 12345, wg 12345, wz 12345, id 12345, fv 12345",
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
    assert pattern_recognizer.REGEX_TIMEOUT_SECONDS == personal.LIMIT_S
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


@pytest.mark.parametrize(
    ("said", "read"),
    [
        ("honda cb500f 2021", "honda [AUTO_1] 2021"),
        ("ubezpieczyć BMW R1250GS", "ubezpieczyć BMW [AUTO_1]"),
        ("kod START20", "kod [AUTO_1]"),
        ("faktura AB29172", "faktura [AUTO_1]"),
        ("numer przelewu 541 780 439 061", "numer przelewu 541 [TELEFON_1]"),
        ("mam wy 13424 od roku", "mam wy 13424 od roku"),
        ("Yamaha MT-07, TK 8981", "Yamaha MT-07, TK 8981"),
        ("Mam WZ 27453, co z OC?", "Mam WZ 27453, co z OC?"),
        ("tablice jeszcze XT-482-N", "tablice jeszcze [AUTO_1]-N"),
        ("Opel Insignia, nr SC\n6A130", "Opel Insignia, nr SC\n6A130"),
        ("PESEL: 89O21554963", "PESEL: 89O21554963"),
        ("pesel 500910088", "pesel [TELEFON_1]"),
    ],
)
def test_the_known_mistakes_of_decision_0025(said: str, read: str) -> None:
    """Not wanted, only known: the decision lists them, and this shows when the list is old."""
    assert mask(said, {}).text == read


async def test_words_that_wait_for_the_end_of_a_placeholder_are_never_lost() -> None:
    async def events() -> AsyncGenerator[Text | Said]:
        for event in (Text("Auto [AU"), Said("Tak, "), Said("[AUTO_"), Said("1] i [AU")):
            await asyncio.sleep(0)
            yield event

    seen = [one async for one in put_back(events(), {PLATE: "GD 4512K"}, (Text, Said))]
    assert seen == [
        *(Text("Auto "), Text("[AU"), Said("Tak, ")),
        *(Said("GD 4512K i "), Said("[AU")),
    ]


async def test_a_bracket_that_opens_no_placeholder_does_not_hold_the_words() -> None:
    async def events() -> AsyncGenerator[Text]:
        yield Text("[zdanie z warunków, które")
        await asyncio.Event().wait()

    async with asyncio.timeout(1), aclosing(put_back(events(), {}, (Text,))) as shown:
        assert await anext(shown) == Text("[zdanie z warunków, które")


# Mistakes found with random numbers: an example shows one of them, these show the whole class.
CODES = 689
CHANCE = random.Random(9)  # noqa: S311 -- a draw that can be repeated, not a secret
TIMES = range(300)
# As a page, a PDF, a sheet and a careless hand write them between the digits.
GAPS = ("  ", ".", " - ", "\u00a0", "\u202f", "\u2009", "\u2011", "\u2013")


def digits(count: int) -> str:
    return "".join(CHANCE.choice("0123456789") for _ in range(count))


def weighed(number: str, weights: tuple[int, ...]) -> int:
    return sum(int(sign) * weight for sign, weight in zip(number, weights, strict=True))


def pesel() -> str:
    year = CHANCE.randint(1935, 2008)
    month = CHANCE.randint(1, 12) + (20 if year >= 2000 else 0)
    number = f"{year % 100:02}{month:02}{CHANCE.randint(1, 28):02}{digits(4)}"
    return f"{number}{-weighed(number, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)) % 10}"


def nip() -> str:
    # The ministry of finance gives out no other: [1-9]((\d[1-9])|([1-9]\d))\d{7}.
    while (
        (check := weighed(number := digits(9), (6, 5, 7, 2, 3, 4, 5, 6, 7)) % 11) == 10
        or number[0] == "0"
        or number[1:3] == "00"
    ):
        pass
    return f"{number}{check}"


def plate() -> tuple[str, str]:
    regions, ones, twos = CHANCE.choice(DISTRICTS)
    a, b = (CHANCE.choice("ACEFGHJKLMNPRSTUVWXY") for _ in range(2))
    if CHANCE.random() < 0.5:
        shapes = (digits(5), digits(4) + a, digits(3) + a + b, digits(1) + a + digits(3))
        return CHANCE.choice(regions) + CHANCE.choice(ones), CHANCE.choice(shapes)
    shapes = (a + digits(3), digits(2) + a + b, digits(1) + a + digits(2), a + b + digits(2))
    return CHANCE.choice(regions) + CHANCE.choice(twos.split()), CHANCE.choice(shapes)


def vin() -> str:
    signs = "ABCDEFGHJKLMNPRSTUVWXYZ0123456789"
    return "W" + "".join(CHANCE.choice(signs) for _ in range(10)) + digits(6)


def test_a_pesel_in_groups_is_hidden_next_to_any_number() -> None:
    for _ in TIMES:
        p = pesel()
        for one in (f"{p[:6]} {p[6:]}", f"{p[:3]} {p[3:6]} {p[6:9]} {p[9:]}"):
            assert mask(f"ul. Długa 5 {one}", {}) == Masked("ul. Długa 5 [PESEL]", {})
            assert mask(f"PL-123456 {one}", {}) == Masked("PL-123456 [PESEL]", {})
            assert mask(f"{one} 601 234 567", {}).text == f"[PESEL] {PHONE}"


def test_what_the_agent_needs_and_what_is_no_personal_data_always_stays() -> None:
    for _ in TIMES:
        said = f"rejestracja szkody, polisa PL{digits(6)}, szkoda SZK{digits(6)}"
        assert mask(said, {}).text == said
        account = " ".join([digits(2), *(digits(4) for _ in range(6))])
        said = f"PL-{digits(6)}, szkoda SZK-{digits(6)}, vin {vin()}, konto PL {account}"
        assert mask(said, {}).text == said


def test_every_pesel_nip_and_mobile_is_hidden_however_it_is_grouped() -> None:
    for _ in TIMES:
        p, n, m = pesel(), nip(), f"60{digits(7)}"
        for one in (
            p,
            f"{p[:6]} {p[6:]}",
            f"{p[:3]} {p[3:6]} {p[6:9]} {p[9:]}",
            f"{p[:4]}-{p[4:]}",
            *(f"{p[:6]}{gap}{p[6:]}" for gap in GAPS),
        ):
            assert mask(f"Dane: {one}.", {}).text == "Dane: [PESEL]."
        for one in (n, *(gap.join((n[:3], n[3:6], n[6:8], n[8:])) for gap in ("-", *GAPS))):
            assert mask(f"firma {one}", {}).text == "firma [NIP]"
        for one in (
            m,
            f"+48 {m}",
            f"{m[:3]}-{m[3:6]}-{m[6:]}",
            f"{m[:3]} {m[3:5]} {m[5:7]} {m[7:]}",
            *(gap.join((m[:3], m[3:6], m[6:])) for gap in GAPS),
        ):
            assert mask(f"nr {one}", {}).text == f"nr {PHONE}"


def test_every_plate_with_a_code_of_the_regulation_is_hidden() -> None:
    for _ in TIMES:
        code, rest = plate()
        # Volkswagen, a customer's id, a delivery note and an invoice.
        if code in {"VW", "ID", "WZ", "FV"}:
            continue
        for gap in ("", " ", "-", "  ", "\u00a0"):
            assert mask(f"sprawca {code}{gap}{rest} uciekł", {}).text == f"sprawca {PLATE} uciekł"
        assert mask(f"mój nr rej {code} {rest}".lower(), {}).text == f"mój nr rej {PLATE}"


def test_numbers_next_to_each_other_are_hidden_apart() -> None:
    """The end of one and the beginning of the next can look like a third, by chance too."""
    wrong = 0
    for _ in range(600):
        p, n, m, (code, rest) = pesel(), nip(), f"60{digits(7)}", plate()
        forms = {
            "[PESEL]": (p, f"{p[:6]} {p[6:]}", f"{p[:3]} {p[3:6]} {p[6:9]} {p[9:]}"),
            "[NIP]": (
                n,
                f"{n[:3]}-{n[3:6]}-{n[6:8]}-{n[8:]}",
                f"{n[:3]}-{n[3:5]}-{n[5:7]}-{n[7:]}",
            ),
            PHONE: (m, f"+48 {m}", f"{m[:3]} {m[3:6]} {m[6:]}", f"{m[:3]}-{m[3:6]}-{m[6:]}"),
            PLATE: (f"{code}{rest}", f"{code} {rest}"),
        }
        kinds = CHANCE.sample(sorted(forms), 3)
        between = CHANCE.choice([" ", "\n", ", ", " i "])
        said = between.join(CHANCE.choice(forms[kind]) for kind in kinds)
        wrong += mask(said, {}).text != between.join(kinds)
    assert wrong <= 6


def test_the_table_has_every_code_of_the_regulation() -> None:
    """689, counted in the three acts: a draw from the same table cannot see that one is gone."""
    codes = {
        region + end
        for regions, ones, twos in DISTRICTS
        for region in regions
        for end in (*ones, *twos.split())
    }
    assert len(codes) == CODES
