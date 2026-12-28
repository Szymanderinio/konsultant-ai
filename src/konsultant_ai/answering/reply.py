"""The reply of the answering model, checked while it streams (decision 0019).

The model writes the numbers of its sentences first and the answer after them, so the quotes are
known before the first word of the answer comes out.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import ClassVar, Literal, cast

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic_core import from_json

from konsultant_ai.answering.sentences import Sentence, numbered
from konsultant_ai.corpus.sources import Source
from konsultant_ai.retrieval.chunking import Chunk

type Reason = Literal["not_in_terms", "disputed", "broken"]


class Reply(BaseModel):
    """The order of the fields is the order in which the model writes them."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    sentences: list[int]
    answer: str


@dataclass(frozen=True, slots=True)
class Citation:
    document: str
    variant: str
    page: int
    text: str


class NoAnswerError(Exception):
    """There is nothing that the customer may read."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


def cited(
    numbers: Sequence[int], passages: Sequence[Chunk], sources: Mapping[str, Source]
) -> list[Citation]:
    """The text of the sentences, when each of them exists and the terms do not dispute it."""
    if not numbers:
        raise NoAnswerError("not_in_terms")
    sentences = numbered(passages)
    if any(number not in sentences for number in numbers):
        raise NoAnswerError("broken")
    runs = _runs([sentences[number] for number in sorted(set(numbers))])
    if any(_disputed(run, sources[run.passage.document]) for run in runs):
        raise NoAnswerError("disputed")
    return [_quote(run) for run in runs]


def _runs(sentences: Sequence[Sentence]) -> list[Sentence]:
    """Neighbours on one page together: a quote shows the page on which it starts."""
    runs: list[Sentence] = []
    for sentence in sentences:
        if runs and runs[-1].end == sentence.start and _place(runs[-1]) == _place(sentence):
            sentence = Sentence(sentence.passage, runs.pop().start, sentence.end)
        runs.append(sentence)
    return runs


def _place(run: Sentence) -> tuple[int, int]:
    return id(run.passage), run.passage.page_at(_start(run))


def _start(run: Sentence) -> int:
    """Where the quote starts: the title in front of a chunk can come from another page."""
    return run.passage.title if run.start < run.passage.title < run.end else run.start


def _quote(run: Sentence) -> Citation:
    passage, start = run.passage, _start(run)
    text = Sentence(passage, start, run.end).text
    return Citation(passage.document, passage.variant, passage.page_at(start), text)


def _disputed(run: Sentence, source: Source) -> bool:
    text = " ".join(run.text.split())
    first, last = run.passage.page_at(_start(run)), run.passage.page_at(run.end - 1)
    return any(
        any(first <= page <= last for page in mark.pages)
        and any(words in text for words in mark.words)
        for mark in source.disputed
    )


class CheckedReply:
    """Takes the reply piece by piece and gives back the part of the answer that is new."""

    def __init__(self, passages: Sequence[Chunk], sources: Mapping[str, Source]) -> None:
        self.citations: list[Citation] = []
        self.answer: str = ""
        self.raw: str = ""
        self._passages: Sequence[Chunk] = passages
        self._sources: Mapping[str, Source] = sources

    def add(self, piece: str) -> str:
        self.raw += piece
        try:
            read = cast(
                object, from_json(self.raw.lstrip() or "{}", allow_partial="trailing-strings")
            )
        except ValueError as error:
            raise NoAnswerError("broken") from error
        if not isinstance(read, dict) or "answer" not in read:
            return ""
        try:
            reply = Reply.model_validate(read)
        except ValidationError as error:
            raise NoAnswerError("broken") from error
        if not reply.answer.strip():
            return ""  # read to the end: the provider counts the tokens in the last piece
        if not self.citations:
            self.citations = cited(reply.sentences, self._passages, self._sources)
        new = reply.answer[len(self.answer) :]
        self.answer = reply.answer
        return new

    def end(self) -> None:
        """The stream is over: a reply that was cut off is not an answer."""
        try:
            reply = Reply.model_validate_json(self.raw)
        except ValidationError as error:
            raise NoAnswerError("broken") from error
        if not reply.sentences and not self.answer:
            raise NoAnswerError("not_in_terms")
        if not reply.sentences or not self.answer:
            raise NoAnswerError("broken")
