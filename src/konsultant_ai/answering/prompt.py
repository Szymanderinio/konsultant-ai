"""What the answering model reads: the rules, the passages and the question."""

from collections.abc import Mapping, Sequence
from html import escape
from typing import Literal, TypedDict

from konsultant_ai.answering.sentences import numbered
from konsultant_ai.retrieval.chunking import Chunk


class Message(TypedDict):
    role: Literal["system", "user"]
    content: str


SYSTEM = """\
You answer customers of a contact centre for motor insurance. You get passages from the insurance
terms and the law that apply to this customer, and the customer's question. Every sentence of the
passages has a number before it, in square brackets. A long sentence can have several numbers.

1. Put into `sentences` the numbers of the sentences that answer the question.
2. Then write `answer` for the customer, in the language of the question. Use only what those
sentences say. Write one to three short, full sentences in plain, everyday words. Speak to the
customer directly, as "you": tell them what to do, what they get and by when. In Polish that is
always "ty" ("masz", "zgłoś", "Twoje auto"), never "Pan" or "Pani". Don't paste the wording of the
terms and don't mention passages or numbers of sentences.
3. If the passages don't answer the question, leave `sentences` and `answer` empty. Something that
the passages don't mention is not the same as something that the insurance doesn't cover, so never
conclude that from their silence. Don't use what you know from elsewhere. Do the same when the
passages contradict each other on what the customer asks.

A passage with a `variant` applies only to that variant of the insurance. When the customer names a
variant, use the passages of that variant and the ones without any."""


def messages(question: str, passages: Sequence[Chunk], titles: Mapping[str, str]) -> list[Message]:
    """`titles` names each document as a customer would see it."""
    shown: list[str] = []
    sentences = numbered(passages)
    for passage in passages:
        variant = f' variant="{escape(passage.variant)}"' if passage.variant else ""
        shown.append(f'<passage document="{escape(titles[passage.document])}"{variant}>')
        shown += [f"[{n}] {s.text}" for n, s in sentences.items() if s.passage is passage]
        shown.append("</passage>")
    listed = "\n".join(shown)
    asked = escape(question, quote=False)  # so that a customer cannot close the tag
    content = f"<passages>\n{listed}\n</passages>\n\n<question>{asked}</question>"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": content}]
