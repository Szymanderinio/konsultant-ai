"""The reply of the answering model, checked while it streams (decision 0019).

The model writes its quotes first and the answer after them. Every quote is looked up in its passage
before the first word of the answer comes out.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar, Literal, cast

from pydantic import BaseModel, ConfigDict, ValidationError
from pydantic_core import from_json

from konsultant_ai.retrieval.chunking import Chunk

type Reason = Literal["not_in_terms", "false_quote", "broken"]

_QUOTATION_MARKS = str.maketrans("„”“", '"""')


class Quote(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    passage: int
    text: str


class Reply(BaseModel):
    """The order of the fields is the order in which the model writes them."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    quotes: list[Quote]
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


def cite(quote: Quote, passages: Sequence[Chunk]) -> Citation | None:
    """The place of the quote in its passage, or None when it is not there word for word. Line
    breaks and the style of quotation marks do not count."""
    words = quote.text.translate(_QUOTATION_MARKS).split()
    if not words or not 1 <= quote.passage <= len(passages):
        return None
    passage = passages[quote.passage - 1]
    pattern = r"\s+".join(re.escape(word) for word in words)
    found = re.search(pattern, passage.text.translate(_QUOTATION_MARKS))
    if found is None:
        return None
    text = passage.text[found.start() : found.end()]
    return Citation(passage.document, passage.variant, passage.page_at(found.start()), text)


class CheckedReply:
    """Takes the reply piece by piece and gives back the part of the answer that is new."""

    def __init__(self, passages: Sequence[Chunk]) -> None:
        self.citations: list[Citation] = []
        self.answer: str = ""
        self._passages: Sequence[Chunk] = passages
        self._raw: str = ""

    def add(self, piece: str) -> str:
        self._raw += piece
        try:
            read = cast(object, from_json(self._raw or "{}", allow_partial="trailing-strings"))
        except ValueError as error:
            raise NoAnswerError("broken") from error
        if not isinstance(read, dict) or "answer" not in read:
            return ""
        try:
            reply = Reply.model_validate(read)
        except ValidationError as error:
            raise NoAnswerError("broken") from error
        if not self.citations:
            self.citations = self._check(reply.quotes)
        new = reply.answer[len(self.answer) :]
        self.answer = reply.answer
        return new

    def end(self) -> None:
        """The stream is over: a reply that was cut off is not an answer."""
        try:
            Reply.model_validate_json(self._raw)
        except ValidationError as error:
            raise NoAnswerError("broken") from error
        if not self.answer.strip():
            raise NoAnswerError("broken")

    def _check(self, quotes: list[Quote]) -> list[Citation]:
        if not quotes:
            raise NoAnswerError("not_in_terms")
        citations = [cite(quote, self._passages) for quote in quotes]
        found = [citation for citation in citations if citation is not None]
        if len(found) < len(citations):
            raise NoAnswerError("false_quote")
        return found
