"""The passages cut into sentences with numbers.

The answering model names the numbers, and the text of the quote comes from the passage: a quote
that is not in the terms cannot come out (decision 0019).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from konsultant_ai.retrieval.chunking import Chunk

SHORTEST = 4  # words
_SHORT_FORMS = "".join(
    rf"(?<!\b{form})"
    for form in ("[Aa]rt", "ust", "pkt", "ppkt", "poz", "rozdz", "Dz", "Urz", "np", "ul", r"T\.U")
)
# "UNIQA TU S.A. - nie później niż", "ustawa z 2003 r. (Dz. U. poz. 1152)"
_GOES_ON = r"(?!(?:(?<=\bS\.A\.)|(?<=\br\.))\s+[(\u2013-])"
_ITEM = r"(?:\d+[a-z]?[.)]|[a-z]\)|[\u2013-])\s"  # "1. ", "2a) ", "b) ", "- "
_END = re.compile(
    rf"{_SHORT_FORMS}\.{_GOES_ON}\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ„(§]|{_ITEM})" + rf"|;\s+|[:,]\s+(?={_ITEM})"
)


@dataclass(frozen=True, slots=True)
class Sentence:
    passage: Chunk
    start: int
    end: int

    @property
    def text(self) -> str:
        return self.passage.text[self.start : self.end].strip()


def numbered(passages: Sequence[Chunk]) -> dict[int, Sentence]:
    """The numbers go on from one passage to the next."""
    places = [
        Sentence(passage, *span)
        for passage in passages
        for span in spans(passage.text, passage.items)
    ]
    return dict(enumerate(places, start=1))


def spans(text: str, items: Sequence[int] = ()) -> list[tuple[int, int]]:
    """Where each sentence starts and ends. Together they are the whole text.

    A sentence ends where an item of the passage does, and never at a comma inside one: a customer
    would read a part of a condition, or two conditions as one. A very short part goes with its
    neighbour.
    """
    cuts = sorted({0, *items, *(end.end() for end in _END.finditer(text)), len(text)})
    joined: list[tuple[int, int]] = []
    for start, stop in pairwise(cuts):
        if joined and len(text[slice(*joined[-1])].split()) < SHORTEST:
            start, _ = joined.pop()
        joined.append((start, stop))
    return joined
