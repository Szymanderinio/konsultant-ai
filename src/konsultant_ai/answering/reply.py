"""The reply of the answering model, checked while it streams (decision 0019).

The model writes the numbers of its sentences first and the answer after them, so the quotes are
known before the first word of the answer comes out.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar, Literal, cast

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic_core import from_json

from konsultant_ai.answering.sentences import Sentence, numbered
from konsultant_ai.retrieval.chunking import Chunk

type Reason = Literal["not_in_terms", "broken"]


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


def cited(numbers: Sequence[int], passages: Sequence[Chunk]) -> list[Citation] | None:
    """The text of the sentences, neighbours as one quote; None when a number does not exist."""
    sentences = numbered(passages)
    if any(number not in sentences for number in numbers):
        return None
    runs: list[Sentence] = []
    for number in sorted(set(numbers)):
        sentence = sentences[number]
        if runs and runs[-1].passage is sentence.passage and runs[-1].end == sentence.start:
            sentence = Sentence(sentence.passage, runs.pop().start, sentence.end)
        runs.append(sentence)
    return [_quote(run) for run in runs]


def _quote(run: Sentence) -> Citation:
    passage = run.passage
    if run.start < passage.title < run.end:
        run = Sentence(passage, passage.title, run.end)
    return Citation(passage.document, passage.variant, passage.page_at(run.start), run.text)


class CheckedReply:
    """Takes the reply piece by piece and gives back the part of the answer that is new."""

    def __init__(self, passages: Sequence[Chunk]) -> None:
        self.citations: list[Citation] = []
        self.answer: str = ""
        self.raw: str = ""
        self._passages: Sequence[Chunk] = passages

    def add(self, piece: str) -> str:
        self.raw += piece
        try:
            read = cast(object, from_json(self.raw or "{}", allow_partial="trailing-strings"))
        except ValueError as error:
            raise NoAnswerError("broken") from error
        if not isinstance(read, dict) or "answer" not in read:
            return ""
        try:
            reply = Reply.model_validate(read)
        except ValidationError as error:
            raise NoAnswerError("broken") from error
        if not reply.sentences and not reply.answer.strip():
            return ""  # read to the end: the provider counts the tokens in the last piece
        if not self.citations:
            self.citations = self._check(reply.sentences)
        new = reply.answer[len(self.answer) :]
        self.answer = reply.answer
        return new

    def end(self) -> None:
        """The stream is over: a reply that was cut off is not an answer."""
        try:
            reply = Reply.model_validate_json(self.raw)
        except ValidationError as error:
            raise NoAnswerError("broken") from error
        if not reply.sentences:
            raise NoAnswerError("not_in_terms")
        if not self.answer.strip():
            raise NoAnswerError("broken")

    def _check(self, sentences: list[int]) -> list[Citation]:
        if not sentences:
            raise NoAnswerError("not_in_terms")
        citations = cited(sentences, self._passages)
        if citations is None:
            raise NoAnswerError("broken")
        return citations
