"""What happens in one turn, in the order in which the customer sees it."""

from dataclasses import dataclass
from typing import Literal

from konsultant_ai.agent.handoff import Reason
from konsultant_ai.agent.store import Claim
from konsultant_ai.answering.answer import Done, Text

type Because = Literal[
    "not_in_terms",
    "disputed",
    "failed",
    "broke_off",
    "claim_unknown",
    "upset",
    "out_of_scope",
    "threat",
    "unchecked",
]


@dataclass(frozen=True, slots=True)
class Checking:
    """The search of the terms has begun."""


@dataclass(frozen=True, slots=True)
class Said:
    """The agent's own words. `Text` is for an answer from the terms, which ends with `Done`."""

    text: str


@dataclass(frozen=True, slots=True)
class Offered:
    """A consultant is offered, and the customer decides."""

    because: Because


@dataclass(frozen=True, slots=True)
class ToConfirm:
    claim: Claim


@dataclass(frozen=True, slots=True)
class Opened:
    number: str
    new: bool  # False: this policy had a claim for this day before


@dataclass(frozen=True, slots=True)
class Crisis:
    """The customer gets the numbers to call. A consultant comes after it, or is offered."""


@dataclass(frozen=True, slots=True)
class HandedOff:
    """A consultant takes over. `because`: what happened in this turn, when something did."""

    reason: Reason
    because: Because | None = None


type AgentEvent = Checking | Text | Done | Said | Offered | ToConfirm | Opened | Crisis | HandedOff
