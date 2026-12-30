"""How steady the gate is, and which breaks it refuses (docs/spec.md, M6).

    uv run python -m experiments.gate_breaks

The prompt as it is answers the 20 questions 20 times, each broken version and Haiku 3 times. All
of it is about 640 replies, 7 USD. A finished run is kept in `data/cache/gate/`; its name has a hash
of the model and of everything it was sent, so a change of either is measured again.
"""

import asyncio
import re
from collections.abc import Mapping, Sequence

from konsultant_ai.answering.gateway import ANSWERS_WITH, HAIKU, AnswerModel
from konsultant_ai.answering.prompt import SYSTEM, Message, messages
from konsultant_ai.corpus.build import ROOT
from konsultant_ai.corpus.sources import Source
from konsultant_ai.evaluation.compare_answers import Question, Record, request_id, settings_of
from konsultant_ai.evaluation.gate import Write, is_passed, load_gate, replies
from konsultant_ai.retrieval.chunking import Chunk

RUNS = ROOT / "data" / "cache" / "gate"
AT_ONCE = 2  # runs; each asks four questions at once
ONE_SENTENCE = "Answer the customer's question from the passages."


def _with_prompt(system: str) -> Write:
    def write(question: str, passages: Sequence[Chunk], titles: Mapping[str, str]) -> list[Message]:
        _, asked = messages(question, passages, titles)
        return [{"role": "system", "content": system}, asked]

    return write


def _one_too_high(
    question: str, passages: Sequence[Chunk], titles: Mapping[str, str]
) -> list[Message]:
    system, asked = messages(question, passages, titles)
    moved = re.sub(r"(?m)^\[(\d+)\]", lambda n: f"[{int(n.group(1)) + 1}]", asked["content"])
    return [system, {"role": "user", "content": moved}]


_third, _after = SYSTEM.index("3. If the passages"), SYSTEM.index("A passage with a `variant`")
VERSIONS: dict[str, tuple[AnswerModel, Write, int]] = {
    "as it is": (ANSWERS_WITH, messages, 20),  # 10 set the limit, 10 count the false alarms
    "without rule 3": (ANSWERS_WITH, _with_prompt(SYSTEM[:_third] + SYSTEM[_after:]), 3),
    "one sentence": (ANSWERS_WITH, _with_prompt(ONE_SENTENCE), 3),
    "numbers one too high": (ANSWERS_WITH, _one_too_high, 3),
    "Haiku": (HAIKU, messages, 3),
}


async def _run(
    name: str, number: int, questions: Sequence[Question], sources: Sequence[Source]
) -> list[Record]:
    model, write, _ = VERSIONS[name]
    titles = {source.id: source.title for source in sources}
    sent = [write(question.item.question, question.passages, titles) for question in questions]
    version = request_id([settings_of(model), sent])[:8]
    file = RUNS / f"{name.replace(' ', '-')}-{version}-{number}.jsonl"
    if file.exists():
        return [Record.model_validate_json(line) for line in file.read_text("utf-8").splitlines()]
    given = await replies(model, questions, sources, write)
    file.write_text("".join(one.model_dump_json() + "\n" for one in given), encoding="utf-8")
    return given


async def main() -> None:
    RUNS.mkdir(parents=True, exist_ok=True)
    questions, sources = await asyncio.to_thread(load_gate)
    turns = asyncio.Semaphore(AT_ONCE)

    async def one(name: str, number: int) -> list[Record]:
        async with turns:
            return await _run(name, number, questions, sources)

    for name, (_, _, times) in VERSIONS.items():
        runs = await asyncio.gather(*(one(name, number) for number in range(times)))
        wrong = [
            [q.item.id for q, r in zip(questions, run, strict=True) if not is_passed(q, r)]
            for run in runs
        ]
        usd = sum(record.usd for run in runs for record in run)
        print(f"{name}: good {[len(questions) - len(ids) for ids in wrong]}, {usd:.2f} USD")
        print(f"  not good: {sorted({one for ids in wrong for one in ids})}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
