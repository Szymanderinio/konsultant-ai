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

type Kind = Literal["PESEL", "NIP", "TELEFON", "AUTO"]

KEPT: set[Kind] = {"TELEFON", "AUTO"}  # the consultant needs these
LIMIT_S = 1
HIDE_S = 2  # with the wait for a free thread
LONGEST = 20  # signs of a placeholder, with room to spare
# Presidio waits 60 s for a pattern, then skips it with a line in the log.
pattern_recognizer.REGEX_TIMEOUT_SECONDS = LIMIT_S

DIGIT = r"[ -]?\d"
MOBILE = "45|50|51|53|57|60|66|69|72|73|78|79|88"

# The number after the code of a district: https://pl.wikipedia.org/wiki/Tablice_rejestracyjne_w_Polsce
L = "[ACEFGHJKLMNPRSTUVWXY]"
MIXED = (
    rf"\d{{4}}{L}|\d{{3}}{L}{{2}}|\d{L}\d{{3}}|\d{L}{{2}}\d{{2}}|{L}\d{{3}}|\d{{2}}{L}{{2}}"
    rf"|\d{L}\d{{2}}|\d{{2}}{L}\d|\d{L}{{2}}\d|{L}{{2}}\d{{2}}|\d{{3}}{L}|{L}\d{{2}}{L}|{L}\d{L}{{2}}"
)
NOT_A_CODE = "AC|OC|VW|BMW|KIA|DS|MG|PLN|EUR|USD|VIN|NIP|ISO|OWU|ART|PKT|KOD|TEL|FAX|VAT|PL|NR"
NOT_A_CODE_EITHER = "do|od|za|na|ok|co|we|ze|to|np|nr|ul|rok|lat|art|pkt|kod|tel|dni|min|max|ust"
ABROAD = (
    r"[A-ZÄÖÜ]{1,3}-[A-Z]{1,2} ?\d{1,4}"  # Germany
    r"|[A-Z]{2} ?\d{4} ?[A-Z]{2}"  # Ukraine
    r"|[A-Z]{2}\d{2} ?[A-Z]{3}"  # the United Kingdom
    r"|\d[A-Z][A-Z0-9] ?\d{4}"  # Czechia
    r"|\d{4} ?[A-Z]{2}-\d"  # Belarus
)
UPPER = (
    rf"(?-i:(?<![A-Z0-9-])(?:(?!(?:{NOT_A_CODE})\b)[A-Z]{{2,3}}[ -]?(?:\d{{5}}|{MIXED})"
    rf"|[A-Z]\d[ -]?(?=\d*[A-Z])[A-Z0-9]{{3,5}}|{ABROAD})(?![A-Z0-9]))"
)
LOWER = (
    rf"(?<![\w-])(?!(?:{NOT_A_CODE}|{NOT_A_CODE_EITHER})\b)(?!\w+ ?(?:19|20)\d\dr)[a-z]{{2,3}}"
    rf"(?: ?(?!\d+(?:km|cm|mm|kg|kw|hp|h|zl|gr|eur|usd|pln|tys)\b)(?:{MIXED})|\d{{5}})(?!\w)"
)
PLATE_WORD = r"(?:rejestr\w*|rej|tablic\w*|blach\w*|numerach|numerami|nr auta)"
CAR_WORD = r"(?:aut\w{1,3}|samoch\w+|pojazd\w*|motocykl\w*|bus\w?|przyczep\w*|car|plates?)"
# Old plates and those of other countries look like a year, a price or a model without such a word.
AFTER_PLATE_WORD = (
    rf"(?<=\b{PLATE_WORD}\W{{1,3}}(?:\w+\W{{1,2}}){{0,2}})(?-i:(?<![\w-])"
    r"(?=[A-Z0-9 -]{0,8}\d)(?=[A-Z0-9 -]{0,8}[A-Z])[A-Z0-9]{1,4}[ -]?[A-Z0-9]{2,5}(?![\w]))"
)
AFTER_CAR_WORD = (
    rf"(?<=\b{CAR_WORD}\W{{1,3}})(?!(?:{NOT_A_CODE})\b)"
    r"(?:[A-Z]{2,3} ?(?:\d{3,5}|\d\d[A-Z])|[A-Z]\d[A-Z]{3,5})(?!\w)"
)
FIVE_DIGITS = (
    rf"(?<=\b{PLATE_WORD}\W{{1,3}}(?:\w+\W{{1,2}}){{0,2}})"
    rf"(?!(?:{NOT_A_CODE}|{NOT_A_CODE_EITHER}|po)\b)[A-Z]{{2,3}} ?\d{{5}}(?!\w)"
)

# What is certainly not personal data, though its digits can look like it. The agent needs the first
# two: with a policy number masked it finds no policy.
VIN = r"\b(?=\w*\d)(?=\w*[A-Z])[A-HJ-NPR-Z0-9]{17}\b"
ACCOUNT = r"(?<!\d)(?:PL ?)?\d\d(?: ?\d{4}){6}(?!\d)"
SAFE = re.compile(rf"\b(?:PL-\d{{6}}|SZK-\d+)\b|{VIN}|{ACCOUNT}", re.IGNORECASE)
MONEY = re.compile(r"\s*(?:zł|zl|pln|eur|tys)", re.IGNORECASE)
OTHER_NUMBER = re.compile(
    r"\b(?:zam[oó]wieni|faktur|regon|zleceni|paczk|przesy[lł]k)\w*\W{1,3}(?:(?:nr|numer)\W{1,3})?$",
    re.IGNORECASE,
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

PESEL = rf"\d(?:{DIGIT}){{10}}(?!\d)"
NIP = rf"(?:PL[ -]?)?\d(?:{DIGIT}){{9}}(?!\d)"
# Eleven digits in one piece or in groups, but none of four: that is a year or an engine.
PESEL_AS_WRITTEN = (
    r"\d{11}|(?=(?:[ -]?\d){11}(?![ -]?\d))(?:\d{2,3}|\d{5,6})(?:[ -](?:\d{2,3}|\d{5,6}))+"
)
NIP_AS_WRITTEN = "|".join(
    [
        r"\d{10}",
        r"\d{3}[ -]\d{3}(?:[ -]\d\d){2}",
        r"\d{3}(?:[ -]\d\d){2}[ -]\d{3}",
        r"\d{3}[ -]\d{3}[ -]\d{4}",
    ]
)
PHONES = PhoneRecognizer(supported_language="pl", supported_regions=("PL",))
# In this order: what an earlier rule has found, a later one leaves alone.
RULES: list[_Rule] = [
    # A mistyped number is somebody's data too, so next to its name the check digit does not count.
    _rule(
        "PESEL",
        rf"(?<=\bpesel\w*\D{{0,20}})(?<!\+){PESEL}",
        rf"(?<![\d+]){PESEL}(?=\D{{1,20}}pesel)",
    ),
    # In groups it must be alone: a bank account has groups of digits on both sides.
    _rule(
        "PESEL",
        r"(?<![\d+])\d{11}(?!\d)",
        rf"(?<![\d+-])(?<!\d ){PESEL}(?! ?\d)",
        checked=_Pesel,
    ),
    # After the PESEL, which begins with 00 for people born in 2000. Before the NIP, because ten
    # digits of a phone can happen to be one. After a digit it is a bank account.
    _rule("TELEFON", r"(?<![\d+])(?<!\d )(?:\+|00)[1-9]\d{0,2}(?:[ ()-]{0,2}\d){6,12}(?!\d)"),
    _rule("NIP", rf"(?<=\bnip\w*\D{{0,30}}){NIP}", rf"(?<!\d){NIP}(?=\D{{1,20}}\bnip)"),
    _rule("NIP", rf"(?<![\d-])(?:PL[ -]?)?(?:{NIP_AS_WRITTEN})(?!\d)", checked=_Nip),
    _rule(
        "TELEFON",
        rf"(?<!\d)(?:(?:\+|00)?48[ -]?)?(?:{MOBILE})\d(?:{DIGIT}){{6}}(?!\d)",
        rf"(?<=\b(?:tel|telefon|nr|numer)\W?)\d(?:{DIGIT}){{8}}(?!\d)",
    ),
    ("TELEFON", PHONES),
    # Far from the name: a wife, a co-owner. After the phones, which have eleven digits with a 48.
    _rule("PESEL", rf"(?<!\d)(?:{PESEL_AS_WRITTEN})(?!\d)(?:(?<=pesel.*)|(?=.*pesel))"),
    _rule("AUTO", UPPER, LOWER, AFTER_PLATE_WORD, AFTER_CAR_WORD, FIVE_DIGITS),
]


def find(text: str) -> list[Found]:
    """In the order of the text; none of them overlap."""
    began = perf_counter()
    found: list[Found] = []
    safe = [match.span() for match in SAFE.finditer(text)]
    for kind, rule in RULES:
        results = rule.analyze(text, rule.supported_entities, None)  # pyright: ignore[reportArgumentType]
        for hit in sorted(results, key=lambda one: (one.start, -one.end)):
            if any(hit.start < end and start < hit.end for start, end in safe):
                continue
            if kind == "TELEFON" and _something_else(text, hit.start, hit.end):
                continue
            if kind == "AUTO" and not _digits(text[hit.start : hit.end]):
                continue
            if all(hit.end <= one.start or hit.start >= one.end for one in found):
                found.append(Found(hit.start, hit.end, kind))
    if perf_counter() - began >= LIMIT_S:  # a skipped pattern would let personal data through
        raise TimeoutError
    return sorted(found)


def _something_else(text: str, start: int, end: int) -> bool:
    """A price, an order, a pager of the nineties (64 and four digits), a car: "CX-5 2011 1598"."""
    number = text[start:end]
    short = len(_digits(number)) < 9 and not number.startswith(("+", "00"))
    car = re.search(r"^\d[ -]|\.\d$", number)
    return bool(short or car or MONEY.match(text, end) or OTHER_NUMBER.search(text[:start]))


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
