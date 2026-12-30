"""Does a quote start or end inside a sentence or a list item? (docs/spec.md, M6)

    uv run --group embeddings --group lemmas python -m experiments.cut_quotes [before]

Reads the replies of Claude Sonnet 5.6 that `make compare-answers` keeps, so right after that
command it is free; when a prompt has changed since, it asks Sonnet about it and pays. `before`
reads the last kept replies to other prompts: a count that says 0 has to find the cut quotes
there.
The borders come from the documents and not from `Chunk.items`: a mistake there would hide itself.
A border of a block is not enough: the PDF reader starts one where a sentence crosses a column or a
page, so the text on both sides of the quote is read too.
"""

import asyncio
import re
import sys
from collections.abc import Iterator
from statistics import median

from konsultant_ai.answering.gateway import SONNET
from konsultant_ai.corpus.blocks import load_blocks
from konsultant_ai.corpus.build import CONVERTED
from konsultant_ai.evaluation.compare_answers import (
    Record,
    load_questions,
    records_file,
    run_model,
)

ITEM = r"(?:\d+[a-z]?[.)]|[a-z]\)|[\u2013-])\s"
END = re.compile(
    rf"(?<!\b[Aa]rt)(?<!\bust)(?<!\bpkt)(?<!\bpoz)(?<!\bDz)(?<!\bnp)\.\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ„(§]|{ITEM})"
    + rf"|;\s+|[:,]\s+(?={ITEM})"
)
WORDS = 60  # characters that are compared at each end of a quote
STOP = re.compile(r"([.,;:!?)]|\b(lub|albo|oraz|i))$")
SHORT_FORM = re.compile(r"\b(art|ust|pkt|ppkt|poz|rozdz|Dz|Urz|np|ul|T\.U)\.$", re.IGNORECASE)


def tails(text: str) -> Iterator[str]:
    """The text from each place where a quote may start."""
    yield text
    for end in END.finditer(text):
        yield text[end.end() :]


def heads(text: str) -> Iterator[str]:
    """The text up to each place where a quote may end."""
    yield text
    for end in END.finditer(text):
        yield text[: end.end()].rstrip()


def is_whole(quote: str, blocks: list[str]) -> bool:
    starts = (tail for block in blocks for tail in tails(block))
    ends = (head for block in blocks for head in heads(block))
    return any(t.startswith(quote[:WORDS]) or quote.startswith(t) for t in starts) and any(
        h.endswith(quote[-WORDS:]) or quote.endswith(h) for h in ends
    )


def goes_on(left: str, right: str) -> bool:
    """One sentence on both sides of this place."""
    if SHORT_FORM.search(left):
        return True
    in_table = "|" in left[-WORDS:] + right[:WORDS]
    return bool(left) and right[:1].islower() and not in_table and not STOP.search(left)


def is_cut(quote: str, blocks: list[str]) -> bool:
    text = " ".join(blocks)
    places = [found.start() for found in re.finditer(re.escape(quote), text)]
    inside = all(
        goes_on(text[:at].rstrip(), quote) or goes_on(quote, text[at + len(quote) :].lstrip())
        for at in places
    )
    return inside or not is_whole(quote, blocks)


def to_read(quote: str, blocks: list[str]) -> bool:
    """No end mark at one side, whatever comes after it: here `goes_on` has the rule of the code, so
    a person reads the quote. The terms leave out the full stop after some whole items too."""
    text = " ".join(blocks)
    return not any(
        (not left or STOP.search(left) or "|" in left[-WORDS:])
        and (STOP.search(quote) or "|" in quote[-WORDS:])
        for left in (text[: at.start()].rstrip() for at in re.finditer(re.escape(quote), text))
    )


def before(now: list[Record], kept: str) -> list[Record]:
    """The last reply to each question that was asked with another prompt."""
    asked = {record.request for record in now}
    older = (Record.model_validate_json(line) for line in kept.splitlines())
    return list({record.id: record for record in older if record.request not in asked}.values())


async def main() -> None:
    questions, sources = await load_questions()
    loaded = {source.id: load_blocks(CONVERTED, source) for source in sources}
    blocks = {name: [" ".join(b.text.split()) for b in found] for name, found in loaded.items()}
    ended = {
        name: [text + ":" * b.is_heading for text, b in zip(blocks[name], found, strict=True)]
        for name, found in loaded.items()
    }
    records = await run_model(SONNET, questions, sources)
    if "before" in sys.argv:
        records = before(records, records_file(SONNET, "service").read_text(encoding="utf-8"))
    quotes = [
        (record.id, quote.document, " ".join(quote.text.split()))
        for record in records
        if record.outcome == "answered"
        for quote in record.citations
    ]
    cut = [one for one in quotes if is_cut(one[2], blocks[one[1]])]
    small = sum(text[0].islower() for _, _, text in quotes)
    print(f"cut: {len(cut)} of {len(quotes)} quotes, in {len({one[0] for one in cut})} answers")
    print(f"start with a small letter, so in the middle of a list: {small}")
    print(f"words of a quote, median: {median(len(text.split()) for _, _, text in quotes):.0f}")
    unsure = [one for one in quotes if one not in cut and to_read(one[2], ended[one[1]])]
    for title, found in {"cut": cut, "no end mark at a side, to be read": unsure}.items():
        print(f"{title}: {len(found)}")
        for question, _, text in found:
            print(f"  {question}: {text[:WORDS]} ... {text[-WORDS:]}")


if __name__ == "__main__":
    asyncio.run(main())
