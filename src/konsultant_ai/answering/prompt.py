"""What the answering model reads: the rules, the passages and the question."""

from collections.abc import Mapping, Sequence
from html import escape
from typing import Literal, TypedDict

from konsultant_ai.retrieval.chunking import Chunk


class Message(TypedDict):
    role: Literal["system", "user"]
    content: str


SYSTEM = """\
You answer customers of a contact centre for motor insurance. You get passages from the insurance
terms and the law that apply to this customer, and the customer's question.

1. Copy into `quotes` the sentences that answer the question, each with the number of its passage.
Copy them word for word, in the language of the passage. Don't shorten a sentence, don't join
sentences from different places and don't correct anything.
2. Then write `answer` for the customer, in the language of the question. Use only what the quotes
say. Write one to three short, full sentences in plain, everyday words. Speak to the customer
directly, as "you": tell them what to do, what they get and by when. Don't paste the wording of the
terms and don't mention passages or quotes.
3. If the passages don't answer the question, leave `quotes` and `answer` empty. Something that the
passages don't mention is not the same as something that the insurance doesn't cover, so never
conclude that from their silence. Don't use what you know from elsewhere. Do the same when the
passages contradict each other on what the customer asks.

A passage with a `variant` applies only to that variant of the insurance. When the customer names a
variant, use the passages of that variant and the ones without any."""


def messages(question: str, passages: Sequence[Chunk], titles: Mapping[str, str]) -> list[Message]:
    """`titles` names each document as a customer would see it."""
    shown = "\n".join(
        f"<passage {_attributes(number, passage, titles)}>\n{passage.text}\n</passage>"
        for number, passage in enumerate(passages, start=1)
    )
    content = f"<passages>\n{shown}\n</passages>\n\n<question>{question}</question>"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}]


def _attributes(number: int, passage: Chunk, titles: Mapping[str, str]) -> str:
    named = {"number": str(number), "document": titles[passage.document]}
    if passage.variant:
        named["variant"] = passage.variant
    return " ".join(f'{name}="{escape(value)}"' for name, value in named.items())
