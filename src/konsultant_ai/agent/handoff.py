"""What a consultant gets when the agent hands a conversation over."""

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict

WANTS, SUMMARY = 200, 500  # characters

type Reason = Literal[
    "customer_asked",
    "no_answer_twice",
    "failed_twice",
    "offered_twice",
    "too_long",
    "crisis",
    "threat_twice",
]


class HandOff(BaseModel):
    """The facts come from code, and the reason too, but for "customer_asked": the model reads it in
    the customer's words, and code knows a yes to the offer. The model writes the two texts, or
    nobody does."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    reason: Reason
    customer_wants: str = ""
    summary: str = ""
    policy_number: str | None = None
    claim_number: str | None = None
    tools: list[str]
    failed: list[str]
