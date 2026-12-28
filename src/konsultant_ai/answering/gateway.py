"""The door to the answering models: one call through LiteLLM, whoever the provider is."""

from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from typing import Literal, cast

import litellm
from pydantic import SecretStr

from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Reply

MAX_TOKENS = 16_000  # the thinking of the model counts too

# LiteLLM 1.114.2 does not know Sonnet 5.6. Without this line it asks for the reply through a tool,
# which does not promise that the quotes come first, and it counts the call as free.
litellm.register_model(
    {"claude-sonnet-5-6": dict(cast(dict[str, object], litellm.model_cost["claude-sonnet-5-5"]))}
)


@dataclass(frozen=True, slots=True)
class AnswerModel:
    name: str  # as LiteLLM writes it: provider/model
    effort: Literal["low", "medium"] | None = None


@dataclass(slots=True)
class Call:
    """What is known about a call when its stream is over."""

    stop: str = ""
    usd: float = 0.0


async def reply_pieces(
    model: AnswerModel, messages: Sequence[Message], key: SecretStr | None, call: Call
) -> AsyncGenerator[str]:
    """The reply as the model writes it: JSON in the shape of `Reply`. The caller sets the deadline
    and closes the generator, which closes the connection."""
    schema = {"name": "reply", "schema": Reply.model_json_schema(), "strict": True}
    response = await litellm.acompletion(
        model=model.name,
        messages=list(messages),
        response_format={"type": "json_schema", "json_schema": schema},
        reasoning_effort=model.effort,
        max_tokens=MAX_TOKENS,
        api_key=key.get_secret_value() if key else None,
        stream=True,
        stream_options={"include_usage": True},
    )
    async with aclosing(cast(litellm.CustomStreamWrapper, response)) as stream:
        async for chunk in stream:
            for choice in chunk.choices:
                call.stop = choice.finish_reason or call.stop
                if choice.delta.content:
                    yield choice.delta.content
            usage = cast(object, getattr(chunk, "usage", None))
            call.usd = cast(float | None, getattr(usage, "cost", None)) or call.usd
