"""Many replies of a Claude model at half the price, for a run that nobody waits for.

LiteLLM has no batches of its own for Claude, so this is the one place that builds the request by
hand. `tests/unit/test_batch.py` compares it with the request that LiteLLM would send.
"""

import asyncio
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from anthropic import AsyncAnthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request
from litellm import cost_per_token
from pydantic import BaseModel, SecretStr

from konsultant_ai.answering.gateway import AnswerModel
from konsultant_ai.answering.prompt import Message

EVERY_S = 30
DISCOUNT = 0.5


class BatchError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Finished:
    raw: str
    usd: float


def params(
    model: AnswerModel, sent: Sequence[Message], shape: type[BaseModel]
) -> MessageCreateParamsNonStreaming:
    if model.effort is None or model.effort == "none" or not model.thinking:
        raise BatchError(f"{model.name}: only a Claude model that thinks, with its effort")
    system, asked = sent
    return {
        "model": model.name.removeprefix("anthropic/"),
        "max_tokens": model.max_tokens,
        "system": system["content"],
        "messages": [{"role": "user", "content": asked["content"]}],
        "thinking": {"type": "adaptive"},
        "output_config": {
            "effort": model.effort,
            "format": {"type": "json_schema", "schema": shape.model_json_schema()},
        },
    }


async def finished(
    model: AnswerModel,
    asked: Mapping[str, Sequence[Message]],
    shape: type[BaseModel],
    key: SecretStr,
) -> dict[str, Finished]:
    """The replies by the ids of `asked`. Half of the replies are not a result: when one is
    missing, this fails, and the batch stays readable for 29 days under the printed id."""
    requests = [
        Request(custom_id=name, params=params(model, sent, shape)) for name, sent in asked.items()
    ]
    async with AsyncAnthropic(api_key=key.get_secret_value()) as client:
        batch = await client.messages.batches.create(requests=requests)
        print(f"{batch.id}: {len(requests)} requests", file=sys.stderr, flush=True)
        while batch.processing_status != "ended":
            await asyncio.sleep(EVERY_S)
            batch = await client.messages.batches.retrieve(batch.id)
        done: dict[str, Finished] = {}
        async for one in await client.messages.batches.results(batch.id):
            if one.result.type == "succeeded":
                message = one.result.message
                raw = "".join(block.text for block in message.content if block.type == "text")
                used = message.usage
                paid = cost_per_token(
                    message.model,
                    prompt_tokens=used.input_tokens,
                    completion_tokens=used.output_tokens,
                    custom_llm_provider="anthropic",
                )
                done[one.custom_id] = Finished(raw, DISCOUNT * sum(paid))
    if missing := asked.keys() - done.keys():
        raise BatchError(f"{batch.id}: no reply to {sorted(missing)}")
    return done
