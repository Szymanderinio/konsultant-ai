"""What a conversation costs, and what of it may change later (decision 0020).

    uv run --group embeddings --group lemmas python -m experiments.agent_history

1. After a search the agent keeps the answer that the customer has read. The other way is to keep
   the passages and let the agent answer from them. The same two messages, three times each way:
   the tokens at the end and the price.
2. One conversation in which the model thought in both turns gets one more message, with its older
   part as it was and changed in five ways. Printed: what the API says.

Needs `make index` and the Claude key; costs about 0.50 USD.
"""

import asyncio
import copy
from collections.abc import Mapping, Sequence
from dataclasses import replace
from statistics import mean
from typing import cast

import litellm
from litellm.exceptions import BadRequestError
from qdrant_client import AsyncQdrantClient

from konsultant_ai.agent.state import from_customer
from konsultant_ai.agent.tools import SearchTerms, Sent, ToolCall, described, open_calls, result
from konsultant_ai.answering.gateway import SONNET, GatewayModel, Step
from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import SOURCES
from konsultant_ai.corpus.sources import load_sources
from konsultant_ai.evaluation.compare_agent import Tools, talk
from konsultant_ai.evaluation.scenarios import TODAY, Scenario
from konsultant_ai.retrieval.lemmas import lemmatizer
from konsultant_ai.retrieval.models import BGE_M3, encoder
from konsultant_ai.retrieval.rerank import BGE, reranker
from konsultant_ai.retrieval.terms import QDRANT_TIMEOUT_S, TermsSearch

TIMES = 3
LIMIT_USD = 1.0
INSURER = "Allianz"
SAID = [
    "Sprawdź, czy polisa PL-204817 jest ważna, i powiedz, ile mam dni na zgłoszenie szkody z AC.",
    "A co, jeśli zgłoszę później?",
]
SCRIPT = Scenario(
    id="t99", kind="two matters", insurer=INSURER, language="pl", turns=[*SAID], tools=[],
    never=[], quoted_turns=[], offer_turn=None, hand_off_turn=None, claims=[], policies_down=False,
)  # fmt: skip
POLICY = '{"covers": "OC, AC", "valid_from": "2026-03-01", "valid_to": "2027-02-28"}'
FROM_PASSAGES = """You are the first-line assistant of a contact centre for motor insurance. Answer
in Polish, in one to three short sentences. What the insurance covers you may say only from the
passages that search_terms returned."""
THINKING = ("thinking_blocks", "reasoning_content", "provider_specific_fields")


async def with_passages(model: GatewayModel, search: TermsSearch) -> tuple[list[Sent], int, float]:
    """The conversation, the tokens of its last request and reply, and its price."""
    messages: list[Sent] = [{"role": "system", "content": FROM_PASSAGES}]
    documents = {s.id for s in load_sources(SOURCES) if s.publisher == INSURER}
    tokens, usd = 0, 0.0

    async def read(call: ToolCall) -> str:
        if call.name != "search_terms":
            return POLICY
        question = SearchTerms.model_validate_json(call.arguments).question
        return "\n\n".join(chunk.text for chunk in await search.chunks(question, documents))

    for said in SAID:
        messages.append(from_customer(said, TODAY, []))
        for _ in range(6):
            step = Step()
            _ = [word async for word in model.step(messages, described(), step)]
            messages.append(step.message)
            tokens, usd = step.tokens_in + step.tokens_out, usd + step.usd
            calls = open_calls(messages)
            messages += [result(call, await read(call)) for call in calls]
            if not calls:
                break
    return messages, tokens, usd


def second_turn(messages: Sequence[Sent]) -> int:
    return [n for n, message in enumerate(messages) if message["role"] == "user"][1]


def thought(messages: Sequence[Sent]) -> int:
    return sum(bool(message.get("thinking_blocks")) for message in messages)


def changed(messages: Sequence[Sent]) -> Mapping[str, Sequence[Sent]]:
    second = second_turn(messages)
    cut = [messages[0], *messages[second:]]
    shorter = copy.deepcopy(list(messages))
    next(m for m in shorter if m["role"] == "tool")["content"] = "[removed]"
    rules: Sent = {"role": "system", "content": f"{FROM_PASSAGES} Be brief."}
    return {
        "none": messages,
        "first turn cut": cut,
        "one tool result shortened": shorter,
        "system prompt changed": [rules, *messages[1:]],
        "first turn cut and all thinking removed": [
            {name: value for name, value in message.items() if name not in THINKING}
            for message in cut
        ],
        "only a summary sent": [messages[0], from_customer("Polisa ważna.", TODAY, [])],
    }


async def main() -> None:
    litellm.suppress_debug_info = True  # five refusals are expected
    settings = Settings()
    client = AsyncQdrantClient(url=settings.qdrant_url, timeout=QDRANT_TIMEOUT_S)
    search = TermsSearch(client, encoder(BGE_M3), lemmatizer(), reranker(BGE))
    model = GatewayModel(SONNET, settings.anthropic_api_key)
    thinks = GatewayModel(replace(SONNET, effort="medium"), settings.anthropic_api_key)
    dsn = settings.postgres_dsn.get_secret_value()
    try:
        await search.load()
        shared = Tools(dsn, model, search, load_sources(SOURCES))
        answers = [await talk(SCRIPT, shared) for _ in range(TIMES)]
        passages = [await with_passages(model, search) for _ in range(TIMES)]
        messages, spent = list[Sent](), 0.0
        while not messages or not thought(messages[second_turn(messages) :]):
            messages, _, usd = await with_passages(thinks, search)
            spent += usd
            if spent > LIMIT_USD:
                raise RuntimeError("the model does not think in the second turn")
    finally:
        search.close()
        await client.close()

    for way, tokens, usd in (
        ("answer kept", [t.context for t in answers], [t.usd for t in answers]),
        ("passages kept", [t for _, t, _ in passages], [u for *_, u in passages]),
    ):
        print(f"{way}: {min(tokens)} to {max(tokens)} tokens at the end, {mean(usd):.3f} USD")

    later = thought(messages[second_turn(messages) :])
    print(f"\n{len(messages)} messages, {thought(messages)} with thinking, {later} of them later")
    print("than the first turn. Changed, then sent:")
    for change, sent in changed(messages).items():
        step = Step()
        more = [*sent, from_customer("Dziękuję, to wszystko.", TODAY, [])]
        try:
            _ = [word async for word in thinks.step(more, described(), step)]
            said = "200"
        except BadRequestError as error:
            said = str(cast(int, error.status_code))
        spent += step.usd
        print(f"  {change}: {said}")
    print(f"\n{spent + sum(t.usd for t in answers) + sum(u for *_, u in passages):.2f} USD")


if __name__ == "__main__":
    asyncio.run(main())
