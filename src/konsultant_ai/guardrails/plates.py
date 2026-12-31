"""What a plate number looks like, as patterns for `personal.py` (decision 0025).

The codes of the districts and the shapes behind them are those of the regulation: Dz.U. 2024 poz.
1709 (annex 13, paragraph 33), with the codes added by 2025 poz. 939 and 2026 poz. 891. Without the
codes a discount such as ZIMA15 or the words "od 2015" look like a plate.
"""

# The letters of a region, its codes of one letter, its codes of two.
DISTRICTS = (
    (
        "DV",
        "BJLWX",
        "BA BL DZ GL GR JA JE KA KL LB LE LU LW MI OA OL PL SR ST SW TR WL WR WW ZA ZG ZL",
    ),
    ("C", "BGTW", "AL BC BR BY CE CH CM GD GR IN LI MG NA RA RY SE SW TR TU WA WL ZN"),
    ("L", "BCUZ", "BI BL CH HR JA KR KS LB LE LU OP PA PU RA RY SW TM UB VB WL ZA"),
    ("F", "GZ", "GW KR MI NW SD SL SU SW WS ZA ZG ZI"),
    ("E", "DLPS", "BE BR KU LA LC LE LW OP PA PD PI PJ RA RW SI SK TM WE WI ZD ZG"),
    ("KJ", "KNRT", "BA BC BR CH DA GR LI MI MY NS NT OL OS PR RA RK SU TA TT WA WI"),
    (
        "WA",
        "ABDEFGHIJKLMNOPRSTUVWXYZ",
        "BR CI GM GR GS KZ LI LS MA ML ND OR OS OT PA PI PL PN PP PR PS PU PW PX PY PZ RA SC SE"
        + " SI SK SZ WE WL WY ZU ZW ZY",
    ),
    ("O", "BKP", "GL KL KR NA NX NY OL PO PR ST"),
    ("RY", "KPTZ", "BI BR DE JA JS KL KR LA LE LS LU MI NI PR PZ RS SA SR ST TA ZE ZR ZZ"),
    ("B", "ILS", "AU BI GR HA IA IB KL LM MN SE SI SK SU WM ZA"),
    ("GX", "ADS", "BY CH CZ DA KA KS KW KY KZ LE MB ND PU SL SP ST SZ TC WE WO"),
    (
        "SI",
        "BCDEGHIJKLMORTWYZ",
        "BE BI BL BN CI CN CZ GL JZ KL LU MI MY PI PS RB RC RS TA TN TR WD WZ ZA ZO ZY",
    ),
    ("T", "K", "BU JE KA KC KI KM KN KP LW OP OS PI SA SK ST SZ"),
    ("N", "EO", "BA BR DZ EB EL GI GO IL KE LI MR NI NM OE OL OP OS OT OX OZ PI SZ WE"),
    (
        "PM",
        "AKLNOPXYZ",
        "CH CT GN GO GS JA KA KE KL KN KO KR KS LE MI NT OB OS OT OZ PL RA SE SL SR SZ TU WA WL"
        + " WR ZL",
    ),
    ("Z", "KSZ", "BI CH DR GL GR GY KA KL KO LO MY PL PY SD SL ST SW SZ WA"),
)
CITY = "|".join(f"[{region}][{ones}]" for region, ones, _ in DISTRICTS)
COUNTY = "|".join(f"[{region}](?:{'|'.join(twos.split())})" for region, _, twos in DISTRICTS)

# Behind the code: a car, a trailer or a motorcycle.
L = "[ACEFGHJKLMNPRSTUVWXY]"
FIVE_SIGNS = rf"\d{{4}}{L}|\d{{3}}{L}{{2}}|\d{L}\d{{3}}|\d{L}{{2}}\d{{2}}"
FOUR_SIGNS = (
    rf"{L}\d{{3}}|\d{{2}}{L}{{2}}|\d{L}\d{{2}}|\d{{2}}{L}\d|\d{L}{{2}}\d|{L}{{2}}\d{{2}}|\d{{3}}{L}"
)
CITY_SHAPE = rf"(?:{FIVE_SIGNS}|{FOUR_SIGNS}|{L}\d{{4}})"
COUNTY_SHAPE = rf"(?:\d{{4}}{L}|\d{{3}}{L}{{2}}|{FOUR_SIGNS}|{L}\d{{2}}{L}|{L}\d{L}{{2}})"
GAP = "[ -]{0,2}"
MIXED = rf"(?:(?:{CITY}){GAP}{CITY_SHAPE}|(?:{COUNTY}){GAP}{COUNTY_SHAPE})"
CODE = rf"(?:{COUNTY}|{CITY})"

CYRILLIC_LIKE = "ABCEHIKMOPTX"  # the letters that Ukraine uses: the same in both alphabets
ABROAD = (
    r"(?!C-HR|CR-V|HR-V|GT-R|OC-AC|AC-OC)[A-ZÄÖÜ]{1,3}-[A-Z]{1,2} ?\d{1,4}"  # Germany
    rf"|(?!OC|PO)[{CYRILLIC_LIKE}]{{2}} ?\d{{4}} ?(?!OC)[{CYRILLIC_LIKE}]{{2}}"  # Ukraine
    r"|[A-Z]{2}-\d{3}-[A-Z]{2}"  # France
    r"|(?![A-Z]X)[A-Z]{2}\d{2} ?[A-Z]{3}"  # the United Kingdom, not "IX35 ROK"
    r"|\d[A-Z][A-Z0-9] ?\d{4}"  # Czechia
    r"|\d{4} ?[A-Z]{2}-\d"  # Belarus
)
UNIT = r"(?:km|cm|mm|kg|kw|hp|h|z[łl]|gr|eur|usd|pln|tys)\b"
# Codes, and what is written like one, that stand before five digits for another reason.
NOT_A_CODE = "ID|WZ|FV"
VOLKSWAGEN = r"(?!VW\b)"  # a code of Wroclaw too, for the time after DW and DX
A_WORD = "po|we|ok|lub|ma"
THOUSANDS = r"(?:MA|OK|PO|WE) \d\d000"  # "AUTO MA 85000 PRZEBIEGU"
SHORT = "str|poz|pl|wg|ona|my|wy|no|it|sz|ccm|op|rp"  # page, item, according to

# The owner's own words, "S5 GRZES". Not "A4 TDI", nor "S8 PRZY" in a message all in capitals.
POWER = r"(?!\w+[ -]\d{3}(?:KM|KW|HP)|\w+[ -](?:19|20)\d\dR)"
ENGINE = r"[A-Z]*(?:DI|SI|CI|TI|HP|TD|CE|GT|LINE|COUPE|AWD|HEV)|T\dAWD"
OWN = (
    rf"(?:(?<=[a-ząćęłńóśźż].*)|(?=.*[a-ząćęłńóśźż]))[B-GK-PR-TWZ]\d[ -]?(?!(?:{ENGINE})\b)"
    r"(?=\d*[A-Z])[A-Z0-9]{3,5}"
)
FIVE_DIGITS = r"(?:\d{5}|(?:\d\d[ -]\d{3}|\d{3}[ -]\d\d)(?![ -]\d))"
UPPER = (
    rf"(?-i:(?<![A-Z0-9-]){VOLKSWAGEN}(?:{MIXED}|(?!(?:{NOT_A_CODE})\b|{THOUSANDS}){CODE}{GAP}{FIVE_DIGITS}"
    # A code that does not exist is a mistyped one, when the rest has the shape of a plate.
    rf"|{POWER}[A-Z]{{2,3}}[ -](?:{FIVE_SIGNS})"
    rf"|{OWN}|{ABROAD})(?![A-Z0-9])(?! ?(?i:{UNIT})))"
)
# "po 12345", "po125m od domu", "po250zl": after a word a number stays. "po12345" is a plate.
# "po 4512k" is one too: Poznan writes most of its plates so.
AFTER_A_WORD = (
    rf"(?:{A_WORD})(?: (?!\d{{4}}[acfjknpsuvxy]\b)\d+[a-z]?\b"
    rf"|(?:\d{{1,4}}|\d{{1,3}}[a-z])\b| ?\dx\d+\b| ?\d+{UNIT})"
)
LOWER = (
    rf"(?<![\w-]){VOLKSWAGEN}(?!\w+ ?(?:19|20)\d\dr)(?!{AFTER_A_WORD})"
    rf"(?:{MIXED}|{CODE}\d{{5}}"
    rf"|(?!(?:{A_WORD}|{SHORT}|{NOT_A_CODE})\b){CODE} \d{{5}})(?!\w)(?! ?{UNIT})"
)
PLATE_WORD = r"(?:rejestr\w*|rej|tablic\w*|blach(?:y|ach|ami)|numerach|numerami|nr auta)"
# "Rejestracja szkody" is what the assistant does, and no plate comes after it.
BETWEEN = r"(?:(?!szk[oó]d)\w+\W{1,2}){0,2}"
CAR_WORD = (
    r"(?:aut\w{1,3}|samoch\w+|pojazd\w*|motocykl\w*|bus\w?|przyczep\w*|sprawc\w+|car|plates?)"
)
# Old plates and those of other countries look like a year, a price or a model without such a word.
NO_PLATE = (  # short words in capitals, and makes of cars before a model
    "OD|DO|PO|ZA|NA|WE|ZE|W|Z|O|U|I|A|NR|ROK|AC|OC|NNW|VIN|NIP|OWU|LUB|TEL|MAM"
    + "|BMW|KIA|VW|AUDI|FIAT|FORD|OPEL|SEAT|[A-Z]{4} "
)
AFTER_PLATE_WORD = (
    rf"(?<=\b{PLATE_WORD}\W{{1,3}}{BETWEEN})(?!\d+ ?{UNIT})(?-i:(?<![\w-])(?!(?:{NO_PLATE})\b)"
    r"(?!\d+ [A-Z]{3})(?=(?:[ -]?[A-Z0-9]){5})"  # "2015 ROKU", "320D"
    r"(?=[A-Z0-9 -]{0,8}\d)(?=[A-Z0-9 -]{0,8}[A-Z])"
    r"(?:[A-Z0-9]{5,9}|[A-Z0-9]{1,4}[ -][A-Z0-9]{2,5})(?!\w))"
    rf"(?![./-]\d)(?! ?{UNIT})"
)
OLD = r"(?-i:(?!BMW|KIA|VIN|NIP|OWU)[A-Z]{3}) ?(?!(?:19|20)\d\d\b)\d{4}"
AFTER_CAR_WORD = (
    rf"(?<=\b{CAR_WORD}\W{{1,3}}){VOLKSWAGEN}"
    rf"(?:(?!(?:{A_WORD})\b){CODE} ?(?:\d{{3,5}}|\d\d[A-Z])|{OLD}|[A-Z]\d[A-Z]{{3,5}})"
    rf"(?!\w)(?! ?{UNIT})"
)
ANY_CASE = (
    rf"(?<=\b{PLATE_WORD}\W{{1,3}}{BETWEEN})"
    rf"(?:{MIXED}|(?!(?:{A_WORD})\b){CODE} ?\d{{5}})(?!\w)(?! ?{UNIT})"
)
AFTER_NUMBER = (  # here "po" is Poznan
    rf"(?<=\b(?:nr|numer\w?) rej\w*\W{{1,3}}){CODE} ?\d{{5}}(?!\w)(?! ?{UNIT})"
)

# Abroad, or with a space before the last letters: only after a word for a plate or for a car.
AFTER_ANY_WORD = rf"(?<=\b(?:{PLATE_WORD}|{CAR_WORD})\W{{1,3}}{BETWEEN})"
MAKE = "VW|MG|DS|BMW|KIA|BYD|MAN|DAF|GMC|RAM|OC|AC"
SPACED = (
    rf"{AFTER_ANY_WORD}(?-i:(?=.*[a-ząćęłńóśźż]|(?<=[a-ząćęłńóśźż].*))(?!(?:{MAKE})\b)"
    r"(?:[A-Z]{1,3} [A-Z]{1,2} \d{2,4}"
    r"|[A-Z]{1,2} \d{2,3} [A-Z]{2,3}"
    rf"|(?:{CITY}) \d{{4}} [A-Z]|(?:{COUNTY}) \d{{3}} [A-Z])(?![A-Z0-9])(?! ?(?i:{UNIT})))"
)
ABROAD_IN_ANY_CASE = rf"{AFTER_ANY_WORD}(?!(?:{A_WORD}|{MAKE})\b)(?:{ABROAD})(?!\w)(?! ?{UNIT})"

PLATES = (
    SPACED,
    ABROAD_IN_ANY_CASE,
    UPPER,
    LOWER,
    AFTER_PLATE_WORD,
    ANY_CASE,
    AFTER_NUMBER,
    AFTER_CAR_WORD,
)
