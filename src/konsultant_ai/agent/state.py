"""What is saved of a conversation after every step, and what a step knows besides."""

import operator
from dataclasses import dataclass
from datetime import date
from html import escape
from typing import Annotated, TypedDict

from langfuse import LangfuseAgent

from konsultant_ai.agent.handoff import Reason
from konsultant_ai.agent.store import Conversation
from konsultant_ai.agent.tools import Sent, described


class SavedClaim(TypedDict):
    policy_number: str
    event_date: str
    description: str


class Answer(TypedDict):
    """To the question whether to open a claim. `said`: the customer wrote something else."""

    yes: bool
    said: str | None


class State(TypedDict):
    """Only what JSON has, so a new process can go on with it."""

    said: str  # what the customer wrote now
    messages: Annotated[list[Sent], operator.add]  # only grows: the API refuses a changed history
    tools: list[Sent]  # as they were when the conversation began
    heard: int  # messages of the customer
    tokens: int  # of the last request and its reply
    steps: int  # replies of the model in this turn
    over: bool  # the turn ends unless a call is still open
    offered: bool  # a consultant, in this turn
    offered_before: bool  # in the turn before
    empty: int  # turns without an answer, one after another
    failures: int  # one after another
    reason: Reason | None  # a consultant takes over
    claim: SavedClaim | None  # shown to the customer, waits for the yes
    confirmed: bool
    policy_number: str | None
    claim_number: str | None
    ran: Annotated[list[str], operator.add]
    failed: Annotated[list[str], operator.add]


class Update(TypedDict, total=False):
    messages: list[Sent]
    heard: int
    tokens: int
    steps: int
    over: bool
    offered: bool
    offered_before: bool
    empty: int
    failures: int
    reason: Reason | None
    claim: SavedClaim | None
    confirmed: bool
    policy_number: str | None
    claim_number: str | None
    ran: list[str]
    failed: list[str]


@dataclass(frozen=True, slots=True)
class Turn:
    """The message being answered, apart from the saved state."""

    conversation: Conversation
    today: date
    trace: LangfuseAgent


def first_state(said: str) -> State:
    return State(
        said=said, messages=[], tools=described(), heard=0, tokens=0, steps=0, over=False,
        offered=False, offered_before=False, empty=0, failures=0, reason=None, claim=None,
        confirmed=False, policy_number=None, claim_number=None, ran=[], failed=[],
    )  # fmt: skip


def next_turn(state: State) -> Update:
    return Update(
        heard=state["heard"] + 1,
        steps=0,
        over=False,
        offered=False,
        offered_before=state["offered"],
        claim=None,
    )


def from_customer(said: str, today: date) -> Sent:
    """The date comes with the message, because the rules in front of it stay as they were."""
    content = f"<today>{today.isoformat()}</today>\n{escape(said, quote=False)}"
    return {"role": "user", "content": content}


def later(state: State, update: Update) -> State:
    """The state as it will be after this step."""
    then = state.copy()
    then.update(update)  # pyright: ignore[reportArgumentType, reportCallIssue]
    then["messages"] = [*state["messages"], *update.get("messages", [])]
    then["ran"] = [*state["ran"], *update.get("ran", [])]
    then["failed"] = [*state["failed"], *update.get("failed", [])]
    return then
