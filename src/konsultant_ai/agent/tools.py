"""The four tools: what the model reads about them, and the shape of what it sends back."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import ClassVar, Literal, cast

from pydantic import BaseModel, ConfigDict, Field

type Sent = dict[str, object]  # a message or a tool, as LiteLLM takes it


def _line(text: str) -> str:
    return " ".join(text.split())


class Arguments(BaseModel):
    """The docstring of each tool is what the model reads about it."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")


class SearchTerms(Arguments):
    """Answer a question from the terms of the customer's insurance and from the law. Use it for
    every question about what the insurance covers, about deadlines, limits, costs or duties. The
    customer reads the answer with its quote at once; you get a copy of it."""

    question: str = Field(
        description=_line("""One full question in the language of the customer, with everything they
        said that matters for the answer: the kind of insurance, the variant, what happened.""")
    )


class CheckPolicy(Arguments):
    """Read the customer's policy: what it covers, the car, from when to when it is valid."""

    policy_number: str = Field(description="As the customer wrote it, for example PL-123456.")


class OpenClaim(Arguments):
    """Ask to open a claim. The system checks the data, shows them to the customer and waits for the
    customer's yes by itself; nothing is opened before that."""

    policy_number: str = Field(description="As the customer wrote it, for example PL-123456.")
    event_date: date = Field(description="The day of the event, YYYY-MM-DD.")
    description: str = Field(
        description=_line("""What happened, one or two sentences in the language of the customer,
        only what they said.""")
    )


class HandOffTo(Arguments):
    """Connect the customer with a human consultant, or offer it. The system decides which, by the
    reason, and tells the customer by itself."""

    reason: Literal["customer_asked", "upset", "out_of_scope"] = Field(
        description=_line("""customer_asked: they ask for a person or say yes to the offer.
        upset: they are angry or complain. out_of_scope: they want something that no tool does.""")
    )
    customer_wants: str = Field(description="What the customer wants, one short phrase in Polish.")
    summary: str = Field(
        description=_line("""For the consultant, in Polish, at most 500 characters: what happened,
        what was checked, what is still open.""")
    )


TOOLS: dict[str, type[Arguments]] = {
    "search_terms": SearchTerms,
    "check_policy": CheckPolicy,
    "open_claim": OpenClaim,
    "hand_off": HandOffTo,
}


def described() -> list[Sent]:
    """The tools as the model gets them."""
    tools: list[Sent] = []
    for name, arguments in TOOLS.items():
        schema = arguments.model_json_schema()
        purpose = _line(cast(str, schema.pop("description")))
        function = {"name": name, "description": purpose, "parameters": schema}
        tools.append({"type": "function", "function": function})
    return tools


@dataclass(frozen=True, slots=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON as the model wrote it


def open_calls(messages: Sequence[Mapping[str, object]]) -> list[ToolCall]:
    """The calls of the last reply that have no result yet: the API refuses a history with one."""
    answered: set[object] = set()
    for message in reversed(messages):
        if message["role"] == "tool":
            answered.add(message["tool_call_id"])
        elif message["role"] == "assistant":
            calls = cast(list[dict[str, object]], message.get("tool_calls") or [])
            return [_call(call) for call in calls if call["id"] not in answered]
    return []


def _call(call: Mapping[str, object]) -> ToolCall:
    function = cast(dict[str, str], call["function"])
    return ToolCall(cast(str, call["id"]), function["name"], function["arguments"] or "{}")


def result(call: ToolCall, content: str) -> Sent:
    return {"role": "tool", "tool_call_id": call.id, "content": content}
