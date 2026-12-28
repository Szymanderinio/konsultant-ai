"""The passages cut into sentences with numbers.

The answering model names the numbers, and the text of the quote comes from the passage: a quote
that is not in the terms cannot come out (decision 0019).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from konsultant_ai.retrieval.chunking import Chunk

LONGEST = 40  # words; a list in the terms can go on for 250 words with commas only
SHORTEST = 4
_SHORT_FORMS = r"(?<!\b[Aa]rt)(?<!\bust)(?<!\bpkt)(?<!\bpoz)(?<!\bDz)(?<!\bnp)(?<!\bnr)(?<!\bS)"
_ITEM = r"(?:\d+[a-z]?[.)]|[a-z]\)|[\u2013-])\s"  # "1. ", "2a) ", "b) ", "- "
_END = re.compile(rf"{_SHORT_FORMS}\.\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ„(§]|{_ITEM})|;\s+|[:,]\s+(?={_ITEM})")
_COMMA = re.compile(r",\s+")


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
    places = [Sentence(passage, *span) for passage in passages for span in spans(passage.text)]
    return dict(enumerate(places, start=1))


def spans(text: str) -> list[tuple[int, int]]:
    """Where each sentence starts and ends. Together they are the whole text."""
    parts: list[tuple[int, int]] = []
    for start, stop in _joined(text, _cuts(text, _END, 0, len(text)), 0):
        if len(text[start:stop].split()) > LONGEST:
            parts += _joined(text, _cuts(text, _COMMA, start, stop), LONGEST)
        else:
            parts.append((start, stop))
    return parts


def _cuts(text: str, end: re.Pattern[str], start: int, stop: int) -> list[tuple[int, int]]:
    ends = [found.end() for found in end.finditer(text, start, stop)]
    return [(a, b) for a, b in pairwise([start, *ends, stop]) if a < b]


def _joined(text: str, parts: list[tuple[int, int]], room: int) -> list[tuple[int, int]]:
    """Neighbours together while they fit in `room` words; a very short part never stays alone."""
    joined: list[tuple[int, int]] = []
    for part in parts:
        if joined:
            start, stop = joined[-1]
            short = len(text[start:stop].split()) < SHORTEST
            if short or len(text[start : part[1]].split()) <= room:
                joined[-1] = (start, part[1])
                continue
        joined.append(part)
    return joined
