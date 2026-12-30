"""The door to the answering models: one call through LiteLLM, whoever the provider is."""

from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Literal, cast

import litellm
from pydantic import BaseModel, SecretStr

from konsultant_ai.answering.prompt import Message
from konsultant_ai.answering.reply import Reply


@dataclass(frozen=True, slots=True)
class AnswerModel:
    name: str  # as LiteLLM writes it: provider/model
    first_words_s: float  # the deadline: longer than the slowest answer measured (decision 0019)
    effort: Literal["none", "low", "medium"] | None = None  # "none": a local model does not think
    thinking: bool = True  # False turns off what Haiku does by itself; Sonnet 5.6 refuses that
    api_base: str | None = None
    context: int | None = None  # tokens; Ollama cuts a longer prompt without a word
    max_tokens: int = 16_000  # the thinking counts too
    temperature: float | None = None  # Claude refuses it


HAIKU = AnswerModel("anthropic/claude-haiku-5-5", 15, "low")
SONNET = AnswerModel("anthropic/claude-sonnet-5-6", 15, "low")
BIELIK = AnswerModel(
    "ollama_chat/SpeakLeash/bielik-minitron-7B-v3.0-instruct:Q4_K_M",
    first_words_s=45,
    api_base="http://127.0.0.1:11434",
    context=16_384,
    max_tokens=600,  # it can write numbers of sentences without an end
)
ANSWERS_WITH = SONNET  # the service, the gate in CI and the batch: a new model meets the gate


def register_local(name: str) -> None:
    """Without this LiteLLM asks Ollama about the model after a reply, on the event loop: every
    customer would wait for that answer."""
    free = {
        "litellm_provider": "ollama_chat",
        "mode": "chat",
        "input_cost_per_token": 0.0,
        "output_cost_per_token": 0.0,
        "cache_read_input_token_cost": 0.0,
        "cache_creation_input_token_cost": 0.0,
    }
    litellm.register_model({name: free})


# What LiteLLM 1.114.3 does not know about our models.
register_local(BIELIK.name)
litellm.register_model(
    {
        # Without this it asks for the reply through a tool, which does not promise that the
        # sentences come first, and it counts the call as free.
        "claude-sonnet-5-6": dict(cast(dict[str, object], litellm.model_cost["claude-sonnet-5-5"])),
    }
)


@dataclass(slots=True)
class Call:
    """What is known about a call when its stream is over."""

    stop: str = ""
    usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0  # with the thinking


async def reply_pieces(
    model: AnswerModel,
    messages: Sequence[Message],
    key: SecretStr | None,
    call: Call,
    shape: type[BaseModel] = Reply,
) -> AsyncGenerator[str]:
    """The reply as the model writes it: JSON in the given shape. The caller sets the deadline and
    closes the generator, which closes the connection."""
    schema = {"name": "reply", "schema": shape.model_json_schema(), "strict": True}
    response = await litellm.acompletion(
        model=model.name,
        messages=list(messages),
        response_format={"type": "json_schema", "json_schema": schema},
        reasoning_effort=model.effort,
        **({} if model.thinking else {"thinking": {"type": "disabled"}}),
        max_tokens=model.max_tokens,
        temperature=model.temperature,
        api_base=model.api_base,
        num_ctx=model.context,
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
            _count(call, chunk)


def _count(call: Call, chunk: object) -> None:
    if isinstance(usage := cast(object, getattr(chunk, "usage", None)), litellm.Usage):
        call.usd = cast(float | None, getattr(usage, "cost", None)) or call.usd
        call.tokens_in, call.tokens_out = usage.prompt_tokens, usage.completion_tokens


@dataclass(slots=True)
class Step(Call):
    """A reply of the agent's model; `message` goes back to it unchanged in every later request."""

    message: dict[str, object] = field(default_factory=dict[str, object])


async def step_words(
    model: AnswerModel,
    messages: Sequence[Mapping[str, object]],
    tools: Sequence[Mapping[str, object]],
    key: SecretStr | None,
    step: Step,
) -> AsyncGenerator[str]:
    """What the model says while it chooses a tool. The whole reply is in `step` at the end."""
    response = await litellm.acompletion(
        model=model.name,
        messages=[dict(message) for message in messages],
        tools=[dict(tool) for tool in tools],
        reasoning_effort=model.effort,
        max_tokens=model.max_tokens,
        api_base=model.api_base,
        api_key=key.get_secret_value() if key else None,
        stream=True,
        stream_options={"include_usage": True},
    )
    chunks: list[object] = []
    async with aclosing(cast(litellm.CustomStreamWrapper, response)) as stream:
        async for chunk in stream:
            chunks.append(chunk)
            _count(step, chunk)
            for choice in chunk.choices:
                step.stop = choice.finish_reason or step.stop
                if choice.delta.content:
                    yield choice.delta.content
    whole = cast(
        litellm.ModelResponse,
        litellm.stream_chunk_builder(chunks),  # pyright: ignore[reportUnknownMemberType]
    )
    step.message = whole.choices[0].message.model_dump(exclude_none=True)


@dataclass(frozen=True, slots=True)
class GatewayModel:
    """An answering model with its key, as `answer` asks it."""

    model: AnswerModel
    key: SecretStr | None = None

    @property
    def name(self) -> str:
        return self.model.name

    @property
    def first_words_s(self) -> float:
        return self.model.first_words_s

    def reply(self, messages: Sequence[Message], call: Call) -> AsyncGenerator[str]:
        return reply_pieces(self.model, messages, self.key, call)

    def step(
        self,
        messages: Sequence[Mapping[str, object]],
        tools: Sequence[Mapping[str, object]],
        step: Step,
    ) -> AsyncGenerator[str]:
        return step_words(self.model, messages, tools, self.key, step)
