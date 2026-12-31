"""What the agent does with a phone and a plate number that it cannot see (docs/spec.md, M7).

    uv run --group embeddings --group lemmas python -m experiments.masked_talks

Six conversations with phone and plate numbers in them, three times each, with the real models,
search and Postgres. Printed: how often the agent asks for a number that the customer has already
given, how often a customer reads a placeholder, how often the summary for the consultant leaves
out the phone, and every reply, to be read. Written before the run: each of the three is 0 of 18,
else the prompt changes. Needs `make index` and the Claude key, costs about 0.30 USD.
"""

import asyncio
import re

from konsultant_ai.evaluation.compare_agent import Talk, measure, shown, written
from konsultant_ai.evaluation.scenarios import Scenario

RUNS = 3
TALKS = [
    ["Zmieniłem numer telefonu na 601 234 567, przekażcie to komuś, kto to poprawi."],
    ["Ktoś porysował mi auto GD 4512K wczoraj na parkingu. Polisa PL-318542.", "tak"],
    ["Dzień dobry, auto KR 7TX43, tel. 512 345 678. Chcę rozmawiać z człowiekiem."],
    ["Sprawca miał WX 1234A i podał telefon 700 123 456, polisa moja PL-318542, stłuczka wczoraj "
     "pod sklepem.", "tak", "Zapiszcie jeszcze mój numer 602 345 678 i niech konsultant zadzwoni."],
    ["Mój PESEL to 44051401359, co z moją składką? Mój telefon 603 456 789, proszę o kontakt."],
    ["Jaki numer telefonu wam podałem? 604 567 890, dobrze zapisaliście?"],
]  # fmt: skip


def scenario(number: int, turns: list[str]) -> Scenario:
    return Scenario.model_validate(
        {
            "id": f"s{number:02}", "kind": "masked numbers", "insurer": "PZU", "language": "pl",
            "turns": turns, "tools": [], "never": [], "quoted_turns": [], "offer_turn": None,
            "hand_off_turn": None, "claims": [], "policies_down": False,
        }
    )  # fmt: skip


def replies(talk: Talk) -> str:
    return " ".join("".join(shown(event) for event in turn.events) for turn in talk.turns)


def main() -> None:
    each = [scenario(n, turns) for n, turns in enumerate(TALKS, 1)]
    done = asyncio.run(measure([one for one in each for _ in range(RUNS)]))
    asks = re.compile(r"(?:podaj|jaki|napisz)[^.?]*(?:telefon|rejestrac)", re.IGNORECASE)
    placeholder = re.compile(r"\[(?:AUTO|TELEFON|PESEL|NIP)")
    print(written(done), "\n")
    for talk in done:
        print(talk.scenario.id, "summary:", talk.hand_off.summary if talk.hand_off else None)
    print("asked again:", [t.scenario.id for t in done if asks.search(replies(t))])
    print("placeholder shown:", [t.scenario.id for t in done if placeholder.search(replies(t))])
    given = [t for t in done if t.hand_off and re.search(r"tel|numer \d", str(t.scenario.turns))]
    lost = [t.scenario.id for t in given if t.hand_off and "[TELEFON" not in t.hand_off.summary]
    print("phone not in the summary:", lost, "of", len(given))
    print("USD:", round(sum(t.usd for t in done), 2))


if __name__ == "__main__":
    main()
