"""Personal data in a customer's message, hidden before anything else reads it (decision 0025).

PESEL and NIP are gone for good. A phone and a plate number become a placeholder such as [AUTO_1];
the original goes to a table of its own, for the consultant.

Presidio finds them: its rule for PESEL knows the check digit, its rule for phones asks the library
of Google. It has no rule for a NIP or a Polish plate, and it leaves a mistyped PESEL alone.
"""

import asyncio
import re
from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from dataclasses import dataclass
from datetime import date
from itertools import count
from time import perf_counter
from typing import Literal, NamedTuple, Protocol, override

from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer, pattern_recognizer
from presidio_analyzer.predefined_recognizers import PhoneRecognizer, PlPeselRecognizer

from konsultant_ai.guardrails.plates import CYRILLIC_LIKE, PLATES

type Kind = Literal["PESEL", "NIP", "TELEFON", "AUTO"]

KEPT: set[Kind] = {"TELEFON", "AUTO"}  # the consultant needs these
LIMIT_S = 1
HIDE_S = 2  # with the wait for a free thread
LONGEST = 20  # signs of a placeholder, with room to spare
# Presidio waits 60 s for a pattern, then skips it with a line in the log.
pattern_recognizer.REGEX_TIMEOUT_SECONDS = LIMIT_S

# A number copied from a page or a PDF has other spaces and dashes, and a Ukrainian types a plate
# with letters that only look Latin. One sign for one sign, so that every place stays the same.
CYRILLIC = "\u0410\u0412\u0421\u0415\u041d\u0406\u041a\u041c\u041e\u0420\u0422\u0425"
PLAIN = str.maketrans(
    dict.fromkeys("\t\u00a0\u2002\u2003\u2007\u2009\u200a\u200b\u202f\u2060\ufeff", " ")
    | dict(zip(CYRILLIC, CYRILLIC_LIKE, strict=True))
    | dict.fromkeys("\u00ad\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-")
)

PAINT = "#"

DATE = r"\d\d?[ ./-]\d\d?[ ./-](?:19|20)\d\d(?!\d)|(?:19|20)\d\d[ ./-]\d\d[ ./-]\d\d(?!\d)"
DIGIT = r"[ \n-]?\d"
MOBILE = "45|50|51|53|57|60|66|69|72|73|78|79|88"
AREA = "1[2-8]|2[2-59]|3[2-4]|4[1-468]|5[24-689]|6[1-3578]|7[14-7]|8[1-79]|9[145]"

# What is certainly not personal data, though its digits can look like it. The agent needs the first
# two: with a policy number masked it finds no policy.
VIN = r"\b(?=\w*\d)(?=\w*[A-Z])[A-HJ-NPR-Z0-9]{17}\b"
ACCOUNT = r"(?<!\d)(?:PL ?)?\d\d(?: ?\d{4}){6}(?!\d)"
PARCEL_LOCKER = r"\bpaczkoma\w+\W{1,3}[A-Z]{3}\d{2,3}[A-Z]{1,3}\b"
# "PL 440514 01359" is a PESEL, and SZK1234 a car from Zabrze.
OURS = r"\b(?:PL-?\d{6}|PL \d{6}(?!(?:[ ./-]?\d){4})|SZK-\d+|SZK ?\d{6})\b"
TOWN = r"(?<![\d-])\d\d-\d{3}(?=,? [^\W\d])"  # 00-950 Warszawa, after the number of a house
PLACE = r"\b\d\d?\.\d{4,}[,;]? ?\d\d?\.\d{4,}\b"  # from a map
SAFE = re.compile("|".join((OURS, VIN, ACCOUNT, PARCEL_LOCKER, TOWN, PLACE)), re.IGNORECASE)
MONEY = re.compile(r"\s*(?:z[łl](?:ot\w+)?|pln|euro?|tys(?:i\w+)?)\b", re.IGNORECASE)
ORDER = r"(?:zam[oó]wieni|faktur|regon|zleceni|paczk|przesy[lł]k)\w{0,3}"
NUMBER = r"(?:nr|numer\w?|id)"
# Only next to "nr": "proszę o ofertę 601234567" is a phone.
CASE = (
    rf"(?:{ORDER}|zam|zlec|ref|(?:klient|zg[lł]oszeni|spraw|transakcj|reklamacj|wnios|um[oó]w"
    r"|ofer|kalkulacj|certyfikat|referencyjn)\w{0,3})"
)
AFTER_ORDER = re.compile(rf"\b(?:{ORDER}|zam|zlec)\W{{1,3}}$", re.IGNORECASE)
AFTER_REGON = re.compile(r"\bregon(?: \w+)?\W{1,3}$", re.IGNORECASE)
TO_CALL = re.compile(r"\b(?:tel|kom[oó]rk|kontakt)\w*\W{0,3}[^\d.;!?]{0,40}$", re.IGNORECASE)
NUMBER_OF_ORDER = re.compile(
    rf"\b(?:{CASE}\W{{1,3}}{NUMBER}|{NUMBER}\W{{1,3}}{CASE})\W{{1,3}}$", re.IGNORECASE
)


class Found(NamedTuple):
    start: int
    end: int
    kind: Kind


@dataclass(frozen=True, slots=True)
class Masked:
    text: str
    originals: dict[str, str]  # all of the conversation, by placeholder


class _Pesel(PlPeselRecognizer):
    """That of Presidio wants eleven digits in a row, and people group them."""

    @override
    def validate_result(self, pattern_text: str) -> bool:
        digits = _digits(pattern_text)
        return _born(digits) and super().validate_result("".join(map(str, digits)))


class _Birthday(PatternRecognizer):
    @override
    def validate_result(self, pattern_text: str) -> bool:
        return _born(_digits(pattern_text))


def _born(digits: list[int]) -> bool:
    """A PESEL begins with a birthday. People born since 2000 have 20 added to the month."""
    a, b, c, d, e, f, *_ = digits
    since_2000, month = divmod(10 * c + d, 20)
    try:
        born = date(1900 + 100 * since_2000 + 10 * a + b, month, 10 * e + f)
    except ValueError:
        return False
    return born <= date.today()


class _Nip(PatternRecognizer):
    @override
    def validate_result(self, pattern_text: str) -> bool:
        *digits, check = _digits(pattern_text)
        # The pattern in the schemas of the ministry of finance (TNrNIP). "0601234567" is a phone.
        if digits[0] == 0 or digits[1:3] == [0, 0]:
            return False
        weights = (6, 5, 7, 2, 3, 4, 5, 6, 7)
        return check == sum(d * w for d, w in zip(digits, weights, strict=True)) % 11


def _digits(text: str) -> list[int]:
    return [int(sign) for sign in text if sign.isdigit()]


def _rule(kind: Kind, *patterns: str, checked: type[PatternRecognizer] | None = None) -> _Rule:
    made = [Pattern(f"{kind} {n}", pattern, 0.5) for n, pattern in enumerate(patterns)]
    return kind, (checked or PatternRecognizer)(
        supported_entity=kind, patterns=made, supported_language="pl"
    )


type _Rule = tuple[Kind, EntityRecognizer]

PIECE = r"(?: {1,3}| ?[./-] ?)?\d"
PESEL = rf"(?!{DATE})\d(?:{PIECE}){{10}}(?!\d)"
NIP = rf"(?!{DATE})(?:PL[ -]?)?\d(?:{PIECE}){{9}}(?!\d)"
# Eleven digits in one piece or in groups, but none of four: that is a year or an engine.
GAP = r"(?: {1,2}|[.-]| - )"
GROUP = r"(?:\d{2,3}|\d{5,6})"
PESEL_AS_WRITTEN = (
    rf"\d{{11}}|(?=(?:{GAP}?\d){{11}}(?!{GAP}?\d)){GROUP}(?:{GAP}{GROUP})+(?!{GAP}?\d)"
)
FAR_PESEL = rf"(?:{PESEL_AS_WRITTEN})(?!\d)(?:(?<=pesel.*)|(?=.*pesel))"
IN_TWO_LINES = r"\d{6} ?\n\d{5}(?!\d)"
OFTEN = "|".join(
    [
        IN_TWO_LINES,
        rf"\d{{6}}{GAP}\d{{5}}",
        rf"\d{{3}}(?:{GAP}\d{{3}}){{2}}{GAP}\d\d",
        rf"\d\d(?:{GAP}\d\d){{2}}{GAP}\d{{5}}",
    ]
)
PHONE_WORD = r"\b(?:tel\w*|kom[oó]rk\w*|kom)\W{0,3}"
# Nobody was born in the month 60 of 1948.
WITH_48 = rf"48[ -]?(?:{MOBILE})"
POLISH = r"48(?:[ ()-]{0,2}\d){9}(?!\d)"


def _nips(gap: str) -> list[str]:
    """With one sign all the way, or the end of a phone and the NIP behind it look like a NIP."""
    return [
        rf"\d{{3}}({gap})\d{{3}}(?:\1\d\d){{2}}",
        rf"\d{{3}}({gap})\d\d\1\d\d\1\d{{3}}",
        rf"\d{{3}}({gap})\d{{3}}\1\d{{4}}",
    ]


NIP_ONE_PIECE = [r"\d{10}", *_nips(r"[.-]| - ")]
NIP_WITH_SPACES = _nips(" {1,2}")
PHONES = PhoneRecognizer(supported_language="pl", supported_regions=("PL",))
# In odd groups it must be alone: "GLC 220 2016 1598" is a car.
PESEL_WITH_ITS_CHECK = _rule(
    "PESEL",
    r"(?<![\d+])\d{11}(?!\d)",
    rf"(?<![\d+-])(?<!\+48 )(?:{OFTEN})(?!\d)",
    rf"(?<![\d+-])(?<!\d[ ./])(?!\d{{3}} (?:19|20)\d\d ){PESEL}(?! ?\d)",
    checked=_Pesel,
)
# In this order: what an earlier rule has found, a later one leaves alone.
PESEL_OR_TWO_LINES = rf"(?:{PESEL}|{IN_TWO_LINES})"
MISTYPED_PESEL = r"(?:\d{10}|\d{12}|\d{6}[ -](?:\d{4}|\d{6}))(?!\d)"
RULES: list[_Rule] = [
    # A mistyped number is somebody's data too, so next to its name the check digit does not count.
    _rule(
        "PESEL",
        rf"(?<=\bpesel\w*\D{{0,20}})(?<!\+)(?<!{PHONE_WORD})(?!{WITH_48}){PESEL_OR_TWO_LINES}",
        rf"(?<![\w+])(?!{WITH_48})(?:{PESEL_AS_WRITTEN})(?=\D{{1,20}}pesel)",
        # A digit is missing, or there is one too many.
        r"(?<=\bpesel[^\W\d]*(?: [^\W\d]{2,8})?\W{0,3})" + MISTYPED_PESEL,
    ),
    PESEL_WITH_ITS_CHECK,
    # Mistyped and far from the name: a wife, a co-owner. With a birthday in it it is no phone.
    _rule("PESEL", rf"(?<!{PHONE_WORD})(?<![\w+]){FAR_PESEL}", checked=_Birthday),
    # After the PESEL, which begins with 00 for people born in 2000. Before the NIP, because ten
    # digits of a phone can happen to be one. After a digit it is a bank account.
    # A parking ticket can begin with 00 too, but a whole number abroad has ten digits or more.
    _rule(
        "TELEFON",
        rf"(?<![\d+])(?:\+|00){POLISH}",
        rf"(?<![\d+])\+(?!{POLISH})[1-9]\d{{0,2}}(?:[ ()-]{{0,2}}\d){{6,12}}(?!\d)",
        rf"(?<![\d+])(?<!\d[ -])00(?!{POLISH})[1-9](?:[ ()-]{{0,2}}\d){{9,14}}(?!\d)",
    ),
    _rule(
        "NIP",
        rf"(?<=\bnip\w*\D{{0,30}})(?!0){NIP}",
        r"(?<=\bnip[^\W\d]*(?: [^\W\d]{2,8})?\W{0,3})(?:\d{9}|\d{11})(?!\d)",
        *(
            rf"(?<![\w+-])(?<!\d ){one}(?=\D{{1,20}}\bnip)"
            for one in NIP_ONE_PIECE + NIP_WITH_SPACES
        ),
    ),
    _rule("NIP", *(rf"(?<![\d-])(?:PL[ -]?)?{one}(?!\d)" for one in NIP_ONE_PIECE), checked=_Nip),
    # One in eleven chance numbers has the right check digit, so with spaces it must be alone, or
    # come after the search for phones.
    _rule(
        "NIP",
        *(rf"(?:\bPL ?|(?<![\d-])(?<!\d )){one}(?! ?\d)" for one in NIP_WITH_SPACES),
        checked=_Nip,
    ),
    _rule(
        "TELEFON",
        # Not the end of a plate, but "numer601234567" is a phone.
        r"(?:(?<!\w)|(?<=[^\W\d_]{5}|\b(?:tel|nr|kom)))(?:(?:\+|00)?48[ -]?|0[ -]?)?"
        + rf"(?:{MOBILE})\d(?:{DIGIT}){{6}}(?!-?\d)",
        rf"(?<=\b(?:tel|telefon|nr|numer)\W?)\d(?:{DIGIT}){{8}}(?!\d)",
        rf"(?<![\w+])(?:00 ?)?380(?:{DIGIT}){{9}}(?!\d)",  # Ukraine, without the plus
        # As people dialled before 2010.
        rf"(?<!\d)\(?0 ?(?:{AREA})\)?[ /-]\d(?:{DIGIT}){{6}}(?!\d)",
        rf"(?<={PHONE_WORD})(?:{MOBILE})\d(?:{DIGIT}){{7}}(?!\d)",  # one digit too many
        # "mam lat 68 605 12 44 81" ends with a mobile phone.
        rf"(?<!\w)(?!\d\d (?:{MOBILE})\d(?: \d\d){{3}}(?!\d))(?:48[ -]?)?"
        + rf"\(?(?:{AREA})\)?[ -](?:\d{{3}}[ -]\d\d[ -]\d\d|\d{{7}})(?!\d)",
    ),
    ("TELEFON", PHONES),
    PESEL_WITH_ITS_CHECK,  # both again, now that no phone is in front of them
    _rule("NIP", *(rf"(?:\bPL ?|(?<!\d)){one}(?!\d)" for one in NIP_WITH_SPACES), checked=_Nip),
    # After the phones, which have eleven digits with a 48.
    _rule("PESEL", rf"(?<!\w){FAR_PESEL}"),
    _rule("AUTO", *PLATES),
]


def find(text: str) -> list[Found]:
    """In the order of the text; none of them overlap."""
    began = perf_counter()
    # What is found or safe is painted over, or the end of a PESEL and the phone behind it would
    # look like one number.
    text = SAFE.sub(_painted, text.translate(PLAIN))
    found: list[Found] = []
    for kind, rule in RULES:
        results = rule.analyze(text, rule.supported_entities, None)  # pyright: ignore[reportArgumentType]
        for hit in sorted(results, key=lambda one: (one.start, -one.end)):
            if kind == "TELEFON" and _something_else(text, hit.start, hit.end):
                continue
            if kind == "AUTO" and not _mixed(text[hit.start : hit.end]):
                continue
            if all(hit.end <= one.start or hit.start >= one.end for one in found):
                found.append(Found(hit.start, hit.end, kind))
        for start, end, _ in found:
            text = text[:start] + PAINT * (end - start) + text[end:]
    if perf_counter() - began >= LIMIT_S:  # a skipped pattern would let personal data through
        raise TimeoutError
    return sorted(found)


def _painted(match: re.Match[str]) -> str:
    return PAINT * len(match[0])


def _mixed(plate: str) -> bool:
    return bool(_digits(plate)) and any(sign.isalpha() for sign in plate)


def _something_else(text: str, start: int, end: int) -> bool:
    """A price, an order, a date, a pager of the nineties (64 and four digits), a car: "CX-5 2011
    1598"."""
    number, before = text[start:end], text[:start]
    if number.startswith("+"):
        return False
    short = len(_digits(number)) < 9 and not number.startswith("00")
    car = re.search(rf"^[1-9][ -]\d\d|\.\d$|(?:/|^\d{{5}} )(?:19|20)\d\d$|^(?:{DATE})", number)
    # An order is mostly in one piece, a phone in groups.
    order = (
        NUMBER_OF_ORDER.search(before)
        or AFTER_REGON.search(before)
        or (number.isdigit() and AFTER_ORDER.search(before) and not TO_CALL.search(before))
    )
    file = before.endswith("_")  # "polisa_601234567.pdf"
    return bool(short or car or order or file or MONEY.match(text, end))


def mask(text: str, originals: Mapping[str, str]) -> Masked:
    """`originals`: of the conversation so far. The same number keeps its placeholder."""
    known, parts, at = dict(originals), list[str](), 0
    for start, end, kind in find(text):
        parts += [text[at:start], _placeholder(kind, text[start:end], known)]
        at = end
    return Masked("".join([*parts, text[at:]]), known)


def _placeholder(kind: Kind, original: str, known: dict[str, str]) -> str:
    if kind not in KEPT:
        return f"[{kind}]"
    for name, before in known.items():
        if name.startswith(f"[{kind}_") and _bare(before) == _bare(original):
            return name
    name = next(name for n in count(1) if (name := f"[{kind}_{n}]") not in known)
    known[name] = original
    return name


def _bare(number: str) -> str:
    signs = "".join(sign for sign in number.casefold() if sign.isalnum())
    return re.sub(r"^(?:0048|48)(?=\d{9}$)", "", signs)


async def hide(text: str, originals: Mapping[str, str]) -> Masked:
    """`mask` in a thread, so that a slow message holds up nobody else."""
    async with asyncio.timeout(HIDE_S):
        return await asyncio.to_thread(mask, text, originals)


def shown(text: str, originals: Mapping[str, str]) -> str:
    """With the numbers themselves, for the customer who wrote them."""
    for placeholder, original in originals.items():
        text = text.replace(placeholder, original)
    return text


class Wordy(Protocol):
    """An event with nothing but words in it."""

    def __init__(self, text: str) -> None: ...

    @property
    def text(self) -> str: ...


async def put_back[E, W: Wordy](
    events: AsyncGenerator[E | W], originals: Mapping[str, str], wordy: tuple[type[W], ...]
) -> AsyncGenerator[E | W]:
    """The events with `shown` words. They come in pieces, and a placeholder can be cut between two
    of them, so an open bracket waits for the next one."""
    held: W | None = None
    async with aclosing(events):
        async for event in events:
            words = event.text if isinstance(event, wordy) else ""
            if held is not None and type(held) is type(event):
                words = held.text + words
            elif held is not None:
                yield held
            held = None
            if not isinstance(event, wordy):
                yield event
                continue
            now, later = _cut(shown(words, originals))
            if now:
                yield type(event)(now)
            if later:
                held = type(event)(later)
    if held is not None:
        yield held


def _cut(words: str) -> tuple[str, str]:
    at = words.rfind("[")
    if at < 0 or "]" in words[at:] or len(words) - at > LONGEST:
        return words, ""
    return words[:at], words[at:]
