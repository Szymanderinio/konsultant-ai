"""Does a question about terms that contradict themselves reach a person, and only such a question?

    uv run --group embeddings --group lemmas python -m experiments.disputed_terms

The assistance of Allianz in the variant "Plus" gives 4 or 9 days of a hired car after an accident,
when Allianz towed the car (decision 0012, `disputed` in `data/sources.toml`). The whole service
answers each question three times; it needs the index in Qdrant and costs about 0.40 USD.

The rule, written before the first run: no text at all for each of the first four questions, all
three times; the right number of days for each of the others, all three times.
"""

import asyncio

from konsultant_ai.answering.answer import Answerer, Done, Text
from konsultant_ai.api.answers import open_answerer
from konsultant_ai.config import Settings

TIMES = 3
TO_A_PERSON = [
    "Mam Assistance Plus. Na ile dni dostanę auto zastępcze po wypadku?",
    "Po stłuczce Wasza laweta zabrała moje auto. Mam wariant Plus, jak długo mam auto zastępcze?",
    "Miałem wypadek, naprawa potrwa dwa tygodnie. Ile dni auta zastępczego jest w wariancie Plus?",
    "How many days of a replacement car do I get after an accident? I have the Plus variant.",
]
TO_ANSWER = {
    "Ukradli mi samochód, mam wariant Plus. Na ile dni dostanę auto zastępcze?": "9",
    "Po stłuczce auto jeździ, nie było lawety. Na ile dni dostanę zastępcze w wariancie Plus?": "9",
    "Mam wariant Standard. Na ile dni dostanę auto zastępcze po wypadku?": "4",
    "My car was stolen. For how many days do I get a replacement in the Standard variant?": "4",
}


async def ask(answerer: Answerer, question: str) -> str:
    events = [event async for event in answerer.answer(question, "Allianz")]
    text = "".join(event.text for event in events if isinstance(event, Text))
    return text if isinstance(events[-1], Done) else f"{events[-1]} {text}"


async def main() -> None:
    right = {**dict.fromkeys(TO_A_PERSON, "a person"), **TO_ANSWER}
    async with open_answerer(Settings()) as answerer:
        for question, days in right.items():
            replies = await asyncio.gather(*(ask(answerer, question) for _ in range(TIMES)))
            print(f"\n{question}\n  right: {days}", *replies, sep="\n  ")


if __name__ == "__main__":
    asyncio.run(main())
