"""`POST /conversations`, and `POST /conversations/{id}/messages`: one message, the answer over SSE.

Events: `checking` (the terms are being searched), `text` and `done` (an answer from the terms with
its quotes), `said` (the agent's own words), `confirm` (the data of a claim, with a yes and a no),
`opened`, `crisis` (the numbers to call; one of the next two follows), `offer` (a consultant, the
customer decides), `handed_off` (a consultant takes over).
"""

import logging
import uuid
from collections.abc import AsyncGenerator
from typing import Annotated, Self, cast

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.sse import EventSourceResponse, ServerSentEvent
from psycopg import OperationalError
from pydantic import BaseModel, Field, model_validator

from konsultant_ai.agent.agent import Agent, HandedOffError, NothingToConfirmError
from konsultant_ai.agent.events import (
    AgentEvent,
    Because,
    Checking,
    Crisis,
    HandedOff,
    Offered,
    Opened,
    Said,
    ToConfirm,
)
from konsultant_ai.agent.store import BusyError, Conversation, UnknownConversationError
from konsultant_ai.answering.answer import Answerer, Text
from konsultant_ai.api.answers import (
    ASK,
    BROKE_OFF,
    CRISIS,
    DISPUTED,
    FAILED,
    NO_ANSWER,
    THREAT,
    UNCHECKED,
    Language,
    done,
    get_answerer,
)

log = logging.getLogger(__name__)

CHECKING: dict[Language, str] = {
    "pl": "Sprawdzam w warunkach Twojego ubezpieczenia.",
    "en": "I'm checking the terms of your insurance.",
}
CONFIRM: dict[Language, str] = {
    "pl": "Sprawdź dane. Czy zgłosić tę szkodę?",
    "en": "Check the details. Shall I report this claim?",
}
OPENED: dict[Language, str] = {
    "pl": "Szkoda jest zgłoszona. Jej numer to {number}.",
    "en": "The claim is reported. Its number is {number}.",
}
OPENED_BEFORE: dict[Language, str] = {
    "pl": "Szkoda z tego dnia jest już zgłoszona. Jej numer to {number}.",
    "en": "A claim for that day is already reported. Its number is {number}.",
}
ANOTHER_EVENT: dict[Language, str] = {
    "pl": "Jeśli to było inne zdarzenie, napisz, że chcesz rozmawiać z konsultantem.",
    "en": "If this was another event, write that you want to talk to a consultant.",
}
CONNECT: dict[Language, str] = {
    "pl": "Łączę Cię z konsultantem.",
    "en": "I'm connecting you with a consultant.",
}
NOTHING: dict[Language, str] = {"pl": "", "en": ""}
WHY: dict[Because, dict[Language, str]] = {
    "not_in_terms": NO_ANSWER,
    "disputed": DISPUTED,
    "failed": FAILED,
    "broke_off": BROKE_OFF,
    "claim_unknown": {
        "pl": "Nie mam potwierdzenia, że zgłoszenie się zapisało.",
        "en": "I have no confirmation that the claim was saved.",
    },
    "upset": NOTHING,  # the model says that it is sorry, or says nothing
    "out_of_scope": {
        "pl": "Nie mogę tego dla Ciebie zrobić.",
        "en": "I can't do that for you.",
    },
    "threat": THREAT,
    "unchecked": UNCHECKED,
}


class NewConversation(BaseModel):
    insurer: str
    language: Language = "pl"


class Started(BaseModel):
    id: uuid.UUID


class Message(BaseModel):
    """What the customer wrote, or the button under the data of a claim."""

    text: str | None = Field(default=None, min_length=1, max_length=1000)
    confirm: bool | None = None

    @model_validator(mode="after")
    def _is_one_of_them(self) -> Self:
        if (self.text is None) == (self.confirm is None):
            raise ValueError("either text or confirm")
        return self


def get_agent(request: Request) -> Agent:
    """What the lifespan put on `app.state`. Tests override this."""
    # Starlette types `Request.app` and `State` attributes as Any; the lifespan sets an Agent.
    return cast(Agent, request.app.state.agent)  # pyright: ignore[reportAny]


async def open_turn(
    conversation: uuid.UUID, message: Message, agent: Annotated[Agent, Depends(get_agent)]
) -> AsyncGenerator[tuple[Conversation, AsyncGenerator[AgentEvent]]]:
    """Refused here, before the stream: once it has started, the status is already 200. The way out
    runs when the stream has ended or the customer has left, and lets the next message in."""
    said = message.text if message.text is not None else bool(message.confirm)
    answered = False
    try:
        async with agent.turn(conversation, said) as turn:
            yield turn
            answered = True
    except UnknownConversationError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such conversation") from error
    except BusyError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, "a message is being answered") from error
    except HandedOffError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, "a consultant has taken over") from error
    except NothingToConfirmError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, "nothing waits for a yes") from error
    except OperationalError as error:
        if answered:  # only the lock is left, and Postgres drops it with the connection
            log.warning("a turn did not end cleanly: %s", type(error).__name__)
            return
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "try again soon") from error


def build_conversations_router() -> APIRouter:
    router = APIRouter(prefix="/conversations", tags=["conversations"])

    @router.post("", status_code=status.HTTP_201_CREATED)
    async def start(asked: NewConversation, agent: Annotated[Agent, Depends(get_agent)]) -> Started:
        if asked.insurer not in agent.insurers:
            known = ", ".join(sorted(agent.insurers))
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"insurer: one of {known}")
        try:
            return Started(id=await agent.start(asked.insurer, asked.language))
        except OperationalError as error:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "try again soon") from error

    @router.post("/{conversation}/messages", response_class=EventSourceResponse)
    async def messages(
        turn: Annotated[tuple[Conversation, AsyncGenerator[AgentEvent]], Depends(open_turn)],
        answerer: Annotated[Answerer, Depends(get_answerer)],
    ) -> AsyncGenerator[ServerSentEvent]:
        conversation, events = turn
        async for event in events:
            yield _shown(event, conversation.language, answerer.titles)

    return router


def _shown(event: AgentEvent, language: Language, titles: dict[str, str]) -> ServerSentEvent:
    def fixed(name: str, *sentences: str, **more: object) -> ServerSentEvent:
        text = " ".join(sentence for sentence in sentences if sentence)
        return ServerSentEvent(event=name, data={"text": text, **more})

    match event:
        case Checking():
            return fixed("checking", CHECKING[language])
        case Text(text):
            return fixed("text", text)
        case Said(text):
            return fixed("said", text)
        case ToConfirm(claim):
            return fixed(
                "confirm",
                CONFIRM[language],
                policy_number=claim.policy_number,
                event_date=claim.event_date.isoformat(),
                description=claim.description,
            )
        case Opened(number, new):
            sentence = (OPENED if new else OPENED_BEFORE)[language].format(number=number)
            return fixed("opened", sentence, "" if new else ANOTHER_EVENT[language], number=number)
        case Offered(because):
            return fixed("offer", WHY[because][language], ASK[language])
        case Crisis():
            return fixed("crisis", CRISIS[language])
        case HandedOff(_, because):
            why = WHY[because][language] if because else ""
            return fixed("handed_off", why, CONNECT[language])
        case _:
            return done(event, titles)
