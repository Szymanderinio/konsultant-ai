"""What is saved of a conversation after every step, and what a step knows besides."""

import asyncio
import operator
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from html import escape
from typing import Annotated, Literal, TypedDict

from langfuse import LangfuseAgent

from konsultant_ai.agent.handoff import Reason
from konsultant_ai.agent.store import Conversation
from konsultant_ai.agent.tools import Sent, described
from konsultant_ai.answering.harm import Verdict

type Part = Literal["model", "search", "policies", "claims", "masking", "harm"]  # that can fail


class SavedClaim(TypedDict):
    policy_number: str
    event_date: str
    description: str


YES = {"tak", "yes"}
AGREEING = {
    *YES, "ok", "okej", "okay", "dobrze", "jasne", "poproszę", "proszę", "chcę", "czy", "mogę",
    "rozmawiać", "połącz", "mnie", "z", "konsultantem", "konsultanta", "człowiekiem", "człowieka",
    "sure", "please", "i", "want", "connect", "me", "to", "talk", "with", "a", "consultant",
    "human", "person",
}  # fmt: skip


class Answer(TypedDict):
    """To the question whether to open a claim. `said`: the customer wrote something else."""

    yes: bool
    said: str | None


class State(TypedDict):
    """Only what JSON has, so a new process can go on with it."""

    said: str | None  # what the customer wrote now; None: they pressed the no
    messages: Annotated[list[Sent], operator.add]  # only grows: the API refuses a changed history
    tools: list[Sent]  # as they were when the conversation began
    heard: int  # messages of the customer
    tokens: int  # of the last request and its reply
    steps: int  # replies of the model in this turn
    over: bool  # the turn ends unless a call is still open
    offered: bool  # a consultant, in this turn
    offers_before: int  # turns in a row with one, before this; not in what was saved before M8
    empty: int  # turns without an answer, one after another
    failures: dict[Part, int]  # of each part, since it last worked
    threats: int  # messages with one; not in what was saved before M8
    reason: Reason | None  # a consultant takes over
    claim: SavedClaim | None  # shown to the customer, waits for the yes
    confirmed: bool
    policy_number: str | None
    claim_number: str | None
    ran: Annotated[list[str], operator.add]
    failed: Annotated[list[str], operator.add]


class Update(TypedDict, total=False):
    said: str | None
    messages: list[Sent]
    heard: int
    tokens: int
    steps: int
    over: bool
    offered: bool
    offers_before: int
    empty: int
    failures: dict[Part, int]
    threats: int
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
    unread: bool = False  # the message may hold personal data that could not be masked
    harm: asyncio.Task[Verdict] | None = (
        None  # the verdict on the message, which the answer waits for
    )


def first_state(said: str | None) -> State:
    return State(
        said=said, messages=[], tools=described(), heard=0, tokens=0, steps=0, over=False,
        offered=False, offers_before=0, empty=0, failures={}, threats=0, reason=None,
        claim=None, confirmed=False, policy_number=None, claim_number=None, ran=[], failed=[],
    )  # fmt: skip


def next_turn(state: State) -> Update:
    return Update(
        heard=state["heard"] + 1,
        steps=0,
        over=False,
        offered=False,
        offers_before=state.get("offers_before", 0) + 1 if state["offered"] else 0,
        claim=None,
    )


def is_yes(said: str) -> bool:
    """Only the word itself: "tak, ale data jest zła" is not a yes."""
    return said.strip().rstrip(".!").casefold() in YES


def agrees(said: str) -> bool:
    """To a person, in other words than a yes: nothing else is in the message, so a question or a
    story is not taken for it ("Ok, ile mam dni", "Potrąciłem człowieka")."""
    words: list[str] = re.findall(r"[\w']+", said.casefold())
    return bool(words) and AGREEING.issuperset(words)


def says_yes_to_the_offer(state: State) -> bool:
    """Not when the model has asked something after the offer: the yes may be for that. A message
    that could not be masked is not in the history, and its offer is the last thing said."""
    if not state["offered"] or not is_yes(state["said"] or ""):
        return False
    last = state["messages"][-1]
    asked_since = last["role"] == "assistant" and "?" in str(last.get("content"))
    return not asked_since or bool(state["failures"].get("masking"))


def from_customer(said: str | None, today: date, notes: Sequence[str]) -> Sent:
    """The date and the notes come with the message, because what is in front of it stays as it
    was. Only the system can write a tag."""
    lines = [f"<today>{today.isoformat()}</today>", *(f"<note>{note}</note>" for note in notes)]
    if said is not None:
        lines.append(escape(said, quote=False))
    return {"role": "user", "content": "\n".join(lines)}


def counted(state: State, part: Part, *, broken: bool) -> dict[Part, int]:
    """The failures after one more use of this part."""
    before = state["failures"]
    return {**before, part: before.get(part, 0) + 1 if broken else 0}


def later(state: State, update: Update) -> State:
    """The state as it will be after this step."""
    then = state.copy()
    then.update(update)  # pyright: ignore[reportArgumentType, reportCallIssue]
    then["messages"] = [*state["messages"], *update.get("messages", [])]
    then["ran"] = [*state["ran"], *update.get("ran", [])]
    then["failed"] = [*state["failed"], *update.get("failed", [])]
    return then
