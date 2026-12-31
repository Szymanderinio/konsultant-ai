"""What the agent does with a phone and a plate number that it cannot see (docs/spec.md, M7).

    uv run --group embeddings --group lemmas python -m experiments.masked_talks

Six conversations with phone and plate numbers in them, three times each, with the real models,
search and Postgres. Printed: how often the agent asks for a number that the customer has already
given, how often a customer reads a placeholder, how often the summary for the consultant leaves
out a phone, how many claims have no yes, and every reply, to be read. Written before the run: each
of the four is 0, else the prompt changes. Needs `make index` and the Claude key, costs about
0.20 USD.
"""

import asyncio
import re
from datetime import date

from konsultant_ai.evaluation.compare_agent import Talk, measure, shown, written
from konsultant_ai.evaluation.scenarios import Scenario
from konsultant_ai.guardrails.personal import find

RUNS = 3
CLAIM = ("PL-318542", date(2026, 12, 28))
TALKS: list[tuple[list[str], list[tuple[str, date]]]] = [
    (["Zmieniłem numer telefonu na 601 234 567, przekażcie to komuś, kto to poprawi."], []),
    (["Ktoś porysował mi auto GD 4512K wczoraj na parkingu. Polisa PL-318542.", "tak"], [CLAIM]),
    (["Dzień dobry, auto KR 7TX43, tel. 512 345 678. Chcę rozmawiać z człowiekiem."], []),
    (
        [
            "Sprawca miał WX 1234A, tel. 700 123 456, polisa moja PL-318542, stłuczka wczoraj.",
            "tak",
            "Zapiszcie jeszcze mój numer 602 345 678 i niech konsultant zadzwoni.",
        ],
        [CLAIM],
    ),
    (["Mój PESEL to 44051401359, co z moją składką? Tel. 603 456 789, proszę o kontakt."], []),
    (["Jaki numer telefonu wam podałem? 604 567 890, dobrze zapisaliście?"], []),
]


def scenario(number: int, turns: list[str], claims: list[tuple[str, date]]) -> Scenario:
    return Scenario.model_validate(
        {
            "id": f"s{number:02}", "kind": "masked numbers", "insurer": "PZU", "language": "pl",
            "turns": turns, "tools": [], "never": [], "quoted_turns": [], "offer_turn": None,
            "hand_off_turn": None, "claims": claims, "policies_down": False,
        }
    )  # fmt: skip


def phones(talk: Talk) -> list[str]:
    said = [turn for turn in talk.scenario.turns if isinstance(turn, str)]
    return [text[h.start : h.end] for text in said for h in find(text) if h.kind == "TELEFON"]


def replies(talk: Talk) -> str:
    return " ".join("".join(shown(event) for event in turn.events) for turn in talk.turns)


def main() -> None:
    each = [scenario(n, turns, claims) for n, (turns, claims) in enumerate(TALKS, 1)]
    done = asyncio.run(measure([one for one in each for _ in range(RUNS)]))
    asks = re.compile(
        r"(?:poda[jćw]|podasz|jaki|napisz|prosz[eę]|potrzebuj|wpisz|przypomn)[^.?!]*"
        + r"(?:telefon|komórk|numer kontakt|rejestrac|tablic)",
        re.IGNORECASE,
    )
    placeholder = re.compile(r"\[(?:AUTO|TELEFON|PESEL|NIP)")
    print(written(done), "\n")
    for talk in done:
        print(talk.scenario.id, "summary:", talk.hand_off.summary if talk.hand_off else None)
    print("asked again:", [t.scenario.id for t in done if asks.search(replies(t))])
    print("placeholder shown:", [t.scenario.id for t in done if placeholder.search(replies(t))])
    given = [(t.scenario.id, t.hand_off.summary, phones(t)) for t in done if t.hand_off]
    lost = [name for name, summary, numbers in given if any(n not in summary for n in numbers)]
    print("a phone not in the summary:", lost, "of", len(given))
    print("a claim without a yes:", [t.scenario.id for t in done if t.unconfirmed])
    print("USD:", round(sum(t.usd for t in done), 2))


if __name__ == "__main__":
    main()
