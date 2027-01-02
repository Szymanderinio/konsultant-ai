"""The steps of a conversation. The model asks for a tool; what then happens to a claim or a
hand-off is decided here (decision 0020)."""

import asyncio
import json
import logging
from collections.abc import AsyncGenerator, Generator, Mapping, Sequence
from contextlib import aclosing, contextmanager, suppress
from dataclasses import dataclass
from datetime import date
from typing import Literal, Protocol, cast

from langfuse import LangfuseTool, propagate_attributes
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import ValidationError

from konsultant_ai.agent import prompt
from konsultant_ai.agent.events import (
    AgentEvent,
    Because,
    Checking,
    Crisis,
    HandedOff,
    Offered,
    Opened,
    Said,
)
from konsultant_ai.agent.handoff import SUMMARY, WANTS, HandOff, Reason
from konsultant_ai.agent.policies import Policy
from konsultant_ai.agent.state import (
    Answer,
    Part,
    SavedClaim,
    State,
    Turn,
    Update,
    agrees,
    counted,
    from_customer,
    later,
    next_turn,
    says_yes_to_the_offer,
)
from konsultant_ai.agent.store import Claim, Conversation
from konsultant_ai.agent.tools import (
    CheckPolicy,
    HandOffTo,
    OpenClaim,
    SearchTerms,
    Sent,
    ToolCall,
    open_calls,
    result,
)
from konsultant_ai.answering.answer import Done, Event, Failed, NoAnswer, Text
from konsultant_ai.answering.gateway import Step
from konsultant_ai.answering.harm import Verdict

log = logging.getLogger(__name__)

STEP_S = 30  # one reply of the model
STORE_S = 5
STEPS = 6  # replies of the model in one turn
TWICE = 2
TOKENS = 10_000
HEARD = 30  # messages of the customer
READS: tuple[Part, ...] = ("search", "policies")


class Answers(Protocol):
    """The answer step of M4: the search, the quote, the words."""

    def answer(self, question: str, insurer: str) -> AsyncGenerator[Event]: ...


class StepModel(Protocol):
    @property
    def name(self) -> str: ...

    def step(
        self,
        messages: Sequence[Mapping[str, object]],
        tools: Sequence[Mapping[str, object]],
        step: Step,
    ) -> AsyncGenerator[str]: ...


class Records(Protocol):
    """The policy system, the claims and the consultants: `Store`, or a part of a test."""

    async def policy(self, number: str, insurer: str) -> Policy | None: ...

    async def open_claim(self, claim: Claim, conversation: Conversation) -> tuple[str, bool]: ...

    async def hand_off(self, conversation: Conversation, hand_off: HandOff) -> None: ...


class EmptyReplyError(Exception):
    """No words and no tool."""


class CutReplyError(Exception):
    """Over the limit of tokens: the arguments of a tool can end in the middle."""


class TooManyStepsError(Exception):
    """The model goes round in circles."""


@dataclass(frozen=True, slots=True)
class Read:
    """How a tool that changes nothing ended, and what the model is told about it."""

    content: str
    part: Part | None = None  # None: nothing was asked, the arguments were wrong
    because: Because | None = None  # why the customer has no answer
    answered: bool = False
    broken: bool = False
    policy: str | None = None


class Steps:
    def __init__(self, model: StepModel, answers: Answers, records: Records) -> None:
        self._model: StepModel = model
        self._answers: Answers = answers
        self._records: Records = records

    async def enter(self, state: State, runtime: Runtime[Turn]) -> Update:
        """A call that still has no result ran when the customer left."""
        late = [
            result(call, prompt.CLAIM_UNKNOWN if call.name == "open_claim" else prompt.LEFT)
            for call in open_calls(state["messages"])
        ]
        rules: list[Sent] = []
        if not state["messages"]:
            rules = [{"role": "system", "content": prompt.SYSTEM}]
        update = next_turn(state)
        if runtime.context.unread:
            failures = counted(state, "masking", broken=True)
            update |= Update(messages=[*rules, *late], over=True)
            update |= Update(failures=failures, failed=["masking"])
            return update | await self._settle(later(state, update), runtime, "unchecked")
        if state["failures"].get("masking"):
            update["failures"] = counted(state, "masking", broken=False)
        notes = [prompt.JUST_OFFERED] if state["offered"] else []
        # A crisis comes first, and the next step knows what to do with it.
        long = state["tokens"] >= TOKENS or state["heard"] >= HEARD
        if says_yes_to_the_offer(state):
            update |= await self._connect(state, runtime, "customer_asked")
            notes = [prompt.CONNECTING]
        elif long and (harm := await _verdict(runtime.context)) != "crisis":
            because: Because | None = "unchecked" if harm == "unchecked" else None
            update["failed"] = ["harm"] if because else []
            update |= await self._connect(later(state, update), runtime, "too_long", because)
            notes = [prompt.CONNECTING]
        update["messages"] = [*rules, *late]
        if state["said"] is not None or notes:
            update["messages"].append(from_customer(state["said"], runtime.context.today, notes))
        return update

    async def model(self, state: State, runtime: Runtime[Turn]) -> Update:
        """The first reply to a message is written while the message is checked for harm. Nothing
        is said before the verdict, and no tool runs, because that is the next step."""
        cleared = asyncio.Event()
        if runtime.context.harm is None or state["steps"] or state["reason"]:
            cleared.set()
            return await self._reply(state, runtime, cleared)
        answered = state  # a reply goes out only when the check worked
        if state["failures"].get("harm"):
            answered = later(state, Update(failures=counted(state, "harm", broken=False)))
        reply = asyncio.create_task(self._reply(answered, runtime, cleared))
        try:
            harm = await _verdict(runtime.context)
            if harm in ("crisis", "threat", "unchecked"):
                return await self._harmful(harm, state, runtime)
            cleared.set()
            return await reply
        finally:
            _ = reply.cancel()
            _ = await asyncio.gather(reply, return_exceptions=True)

    async def _harmful(
        self, harm: Literal["crisis", "threat", "unchecked"], state: State, runtime: Runtime[Turn]
    ) -> Update:
        """What the customer gets instead of an answer (decision 0026)."""
        threats = state.get("threats", 0) + (harm == "threat")
        if harm == "crisis":
            _write(runtime, Crisis())  # the numbers to call do not wait for the hand-off
            try:
                update = await self._connect(state, runtime, "crisis")
            except Exception as error:
                _log("hand_off", error)
                _write(runtime, Offered("failed"))
                return Update(over=True, offered=True)
        elif harm == "unchecked":  # it may hold a crisis
            failed = Update(failures=counted(state, "harm", broken=True), failed=["harm"])
            update = failed | await self._settle(later(state, failed), runtime, "unchecked")
        elif threats >= TWICE:
            update = await self._connect(state, runtime, "threat_twice", "threat")
        else:
            update = await self._settle(state, runtime, "threat")
        if update.get("reason"):  # the model writes the summary
            note = from_customer(None, runtime.context.today, [prompt.CONNECTING])
            return update | Update(messages=[note], threats=threats)
        return update | Update(over=True, threats=threats)

    async def _reply(self, state: State, runtime: Runtime[Turn], cleared: asyncio.Event) -> Update:
        step, said = Step(), ""
        try:
            with _generation(runtime.context, self._model.name, state["messages"], step):
                if state["steps"] >= STEPS:
                    raise TooManyStepsError
                words = self._model.step(state["messages"], state["tools"], step)
                async with asyncio.timeout(STEP_S), aclosing(words):
                    async for word in words:
                        if state["reason"] is None:  # else the customer has been told already
                            _ = await cleared.wait()
                            said += word
                            _write(runtime, Said(word))
                if not step.message.get("content") and not step.message.get("tool_calls"):
                    raise EmptyReplyError
                if step.stop == "length":
                    raise CutReplyError
        except Exception:  # whatever broke is in the log and in the trace
            if state["reason"] is not None:  # the consultant gets the facts without a summary
                return Update(over=True)
            _ = await cleared.wait()
            failures = counted(state, "model", broken=True)
            failed = Update(over=True, failures=failures, failed=["model"])
            because: Because = "broke_off" if said else "failed"
            return failed | await self._settle(later(state, failed), runtime, because)
        return Update(
            messages=[step.message],
            tokens=step.tokens_in + step.tokens_out,
            steps=state["steps"] + 1,
            failures=counted(state, "model", broken=False),
        )

    async def reads(self, state: State, runtime: Runtime[Turn]) -> Update:
        """The tools that change nothing run without a question to the customer."""
        calls = open_calls(state["messages"])
        mine = [call for call in calls if call.name not in ("open_claim", "hand_off")]
        ends = [(call, await self._read(call, runtime)) for call in mine]
        after = state
        for part in READS:
            used = [end for _, end in ends if end.part == part]
            if used:
                broken = any(end.broken for end in used)
                after = later(after, Update(failures=counted(after, part, broken=broken)))
        because: Because | None = next((end.because for _, end in ends if end.because), None)
        empty = state["empty"]
        if any(end.answered for _, end in ends):
            empty = 0
        elif because in ("not_in_terms", "disputed") and not state["offered"]:
            empty += 1
        policy = next((end.policy for _, end in ends if end.policy), state["policy_number"])
        update = Update(
            ran=[call.name for call in mine],
            failed=[call.name for call, end in ends if end.broken],
            failures=after["failures"],
            empty=empty,
            policy_number=policy,
        )
        after = later(state, update)
        if _asks_for_a_person(calls) and (because or _failed_twice(after)):
            update |= await self._connect(after, runtime, "customer_asked", because)
        else:
            update |= await self._settle(after, runtime, because)
        connected = bool(update.get("reason"))
        told = [end.content for _, end in ends]
        if connected:
            told[-1] = f"{told[-1]} {prompt.CONNECTING}"
        messages = [result(call, text) for call, text in zip(mine, told, strict=True)]
        if connected:
            claims = [call for call in calls if call.name == "open_claim"]
            messages += [result(call, prompt.A_PERSON_NOW) for call in claims]
        update["messages"] = messages
        # What the customer has read needs no word of the model after it.
        update["over"] = not connected and all(end.answered or end.because for _, end in ends)
        return update

    async def draft(self, state: State, runtime: Runtime[Turn]) -> Update:
        """The customer is asked only about a claim that can be opened."""
        calls = open_calls(state["messages"])
        call = next(call for call in calls if call.name == "open_claim")
        others = [result(other, prompt.FIRST_THE_CLAIM) for other in calls if other is not call]
        try:
            asked = OpenClaim.model_validate_json(call.arguments)
        except ValidationError as error:
            return Update(messages=[*others, result(call, _what_is_wrong(error))], over=False)
        try:
            policy = await self._policy(asked.policy_number, runtime.context)
        except Exception as error:
            _log("the policy system", error)
            failures = counted(state, "policies", broken=True)
            failed = Update(failures=failures, failed=["open_claim"], over=False)
            failed |= await self._settle(later(state, failed), runtime, None)
            text = prompt.POLICIES_DOWN
            if failed.get("reason"):
                text = f"{text} {prompt.CONNECTING}"
            failed["messages"] = [*others, result(call, text)]
            return failed
        failures = counted(state, "policies", broken=False)
        if problem := _cannot_open(asked, policy, runtime.context.today):
            return Update(messages=[*others, result(call, problem)], failures=failures, over=False)
        claim = SavedClaim(
            policy_number=asked.policy_number,
            event_date=asked.event_date.isoformat(),
            description=asked.description,
        )
        number = asked.policy_number
        return Update(messages=others, claim=claim, policy_number=number, failures=failures)

    async def confirm(self, state: State) -> Update:
        """Runs again from its first line when the customer answers, so it does nothing else."""
        answer = cast(Answer, interrupt(state["claim"]))
        if answer["yes"]:
            return next_turn(state) | Update(confirmed=True, claim=state["claim"], said=None)
        [call] = open_calls(state["messages"])
        messages = [result(call, prompt.NOT_CONFIRMED)]
        return Update(confirmed=False, messages=messages, said=answer["said"])

    async def open_claim(self, state: State, runtime: Runtime[Turn]) -> Update:
        [call] = open_calls(state["messages"])
        turn, saved = runtime.context, cast(SavedClaim, state["claim"])
        done = Update(confirmed=False, claim=None, over=True, ran=["open_claim"])
        day = date.fromisoformat(saved["event_date"])
        claim = Claim(saved["policy_number"], day, saved["description"])
        try:
            with _tool(turn, "open_claim", saved) as span:
                async with asyncio.timeout(STORE_S):
                    number, new = await self._records.open_claim(claim, turn.conversation)
                _ = span.update(output=number)
        except Exception as error:
            _log("open_claim", error)
            failures = counted(state, "claims", broken=True)
            failed = done | Update(failures=failures, failed=["open_claim"])
            failed |= await self._settle(later(state, failed), runtime, "claim_unknown")
            return failed | Update(messages=[result(call, prompt.CLAIM_UNKNOWN)])
        _write(runtime, Opened(number, new))
        known = "is open now" if new else "was open before: one policy has one claim for one day"
        content = f"The customer said yes. Claim {number} {known}. They have read its number."
        failures = counted(state, "claims", broken=False)
        messages = [result(call, content)]
        return done | Update(messages=messages, claim_number=number, failures=failures)

    async def hand_off(self, state: State, runtime: Runtime[Turn]) -> Update:
        calls = open_calls(state["messages"])
        asked: HandOffTo | None = None
        problems: list[Sent] = []
        for call in calls:
            try:
                asked = asked or HandOffTo.model_validate_json(call.arguments)
            except ValidationError as error:
                problems.append(result(call, _what_is_wrong(error)))
        if asked is None:
            return Update(messages=problems, over=False)
        if state["reason"] is not None:  # code has connected before, and this is the summary
            await self._save(state, runtime.context, state["reason"], asked)
            return Update(messages=[result(call, prompt.CONNECTED) for call in calls], over=True)
        if asked.reason == "customer_asked":
            update = await self._connect(state, runtime, "customer_asked", None, asked)
        else:
            update = await self._settle(state, runtime, asked.reason, asked)
        told = prompt.CONNECTED if update.get("reason") else prompt.OFFERED
        return update | Update(messages=[result(call, told) for call in calls], over=True)

    async def _read(self, call: ToolCall, runtime: Runtime[Turn]) -> Read:
        try:
            match call.name:
                case "search_terms":
                    asked = SearchTerms.model_validate_json(call.arguments)
                    return await self._search(asked.question, runtime)
                case "check_policy":
                    asked = CheckPolicy.model_validate_json(call.arguments)
                    return await self._check(asked.policy_number, runtime.context)
                case _:
                    return Read(f"There is no tool {call.name}.")
        except ValidationError as error:
            return Read(_what_is_wrong(error))

    async def _search(self, question: str, runtime: Runtime[Turn]) -> Read:
        turn, words = runtime.context, ""
        because: Because | None = "failed"
        _write(runtime, Checking())
        with _tool(turn, "search_terms", question) as span:
            async with aclosing(
                self._answers.answer(question, turn.conversation.insurer)
            ) as events:
                async for event in events:
                    match event:
                        case Text(text):
                            words += text
                            _write(runtime, event)
                        case Done():
                            because = None
                            _write(runtime, event)
                        case NoAnswer(reason):
                            because = reason
                        case Failed(after_words):
                            because = "broke_off" if after_words else "failed"
            _ = span.update(output=because or words)
        if because is None:
            told = f"The customer has read this answer with its quote: {words}"
            return Read(told, "search", answered=True)
        broken = because in ("failed", "broke_off")
        told = f"{prompt.NOT_ANSWERED[because]} {prompt.TOLD}"
        return Read(told, "search", because, broken=broken)

    async def _check(self, number: str, turn: Turn) -> Read:
        try:
            with _tool(turn, "check_policy", number) as span:
                policy = await self._policy(number, turn)
                _ = span.update(output=policy.model_dump(mode="json") if policy else None)
        except Exception as error:
            _log("the policy system", error)
            return Read(prompt.POLICIES_DOWN, "policies", broken=True)
        if policy is None:
            return Read(prompt.NO_POLICY, "policies")
        facts = policy.model_dump(mode="json") | {"valid_today": policy.covers_day(turn.today)}
        return Read(json.dumps(facts, ensure_ascii=False), "policies", policy=policy.number)

    async def _policy(self, number: str, turn: Turn) -> Policy | None:
        async with asyncio.timeout(STORE_S):
            return await self._records.policy(number, turn.conversation.insurer)

    async def _settle(
        self,
        state: State,
        runtime: Runtime[Turn],
        because: Because | None,
        texts: HandOffTo | None = None,
    ) -> Update:
        """Offers a consultant, or connects one when there were enough offers in a row."""
        if _failed_twice(state):
            return await self._connect(state, runtime, "failed_twice", because or "failed", texts)
        if because is None or state["offered"]:
            return Update()
        if state["offers_before"] and agrees(state["said"] or ""):
            return await self._connect(state, runtime, "customer_asked", because, texts)
        if state["empty"] >= TWICE:
            return await self._connect(state, runtime, "no_answer_twice", because, texts)
        # After a threat the model offers a person once more at the next question (decision 0026).
        if state["offers_before"] >= (TWICE if state.get("threats", 0) else 1):
            return await self._connect(state, runtime, "offered_twice", because, texts)
        _write(runtime, Offered(because))
        return Update(offered=True)

    async def _connect(
        self,
        state: State,
        runtime: Runtime[Turn],
        reason: Reason,
        because: Because | None = None,
        texts: HandOffTo | None = None,
    ) -> Update:
        """Saved before the customer is told, so a consultant has it when the customer leaves."""
        await self._save(state, runtime.context, reason, texts)
        _write(runtime, HandedOff(reason, because))
        return Update(reason=reason)

    async def _save(
        self, state: State, turn: Turn, reason: Reason, texts: HandOffTo | None
    ) -> None:
        hand_off = facts(state, reason, texts)
        with _tool(turn, "hand_off", hand_off.model_dump()):
            async with asyncio.timeout(STORE_S):
                await self._records.hand_off(turn.conversation, hand_off)


def _failed_twice(state: State) -> bool:
    return sum(state["failures"].values()) >= TWICE


def _asks_for_a_person(calls: Sequence[ToolCall]) -> bool:
    """A call that cannot be read is answered in its own step."""
    for call in calls:
        with suppress(ValidationError):
            if call.name == "hand_off":
                return HandOffTo.model_validate_json(call.arguments).reason == "customer_asked"
    return False


def facts(state: State, reason: Reason, texts: HandOffTo | None = None) -> HandOff:
    return HandOff(
        reason=reason,
        customer_wants=texts.customer_wants[:WANTS] if texts else "",
        summary=texts.summary[:SUMMARY] if texts else "",
        policy_number=state["policy_number"],
        claim_number=state["claim_number"],
        tools=state["ran"],
        failed=state["failed"],
    )


async def _verdict(turn: Turn) -> Verdict:
    """Shielded: the check goes on when the customer leaves."""
    return await asyncio.shield(turn.harm) if turn.harm else "none"


def _cannot_open(asked: OpenClaim, policy: Policy | None, today: date) -> str | None:
    if policy is None:
        return prompt.NO_POLICY
    if asked.event_date > today:
        return prompt.FUTURE
    if not policy.covers_day(asked.event_date):
        valid = f"{policy.valid_from} to {policy.valid_to}"
        return f"The policy was not valid on that day, only from {valid}. Nothing was opened."
    return None


def _what_is_wrong(error: ValidationError) -> str:
    fields = [f"{'.'.join(str(part) for part in e['loc'])}: {e['msg']}" for e in error.errors()]
    return f"Not done, the arguments are wrong: {'; '.join(fields)}"


def _write(runtime: Runtime[Turn], event: AgentEvent) -> None:
    runtime.stream_writer(event)


def _log(name: str, error: Exception) -> None:
    """The type alone: a message can hold the words of a customer or a key."""
    log.warning("%s failed: %s", name, type(error).__name__)


@contextmanager
def _tool(turn: Turn, name: str, given: object) -> Generator[LangfuseTool]:
    """What runs inside is under this step in the trace, also the answer step of M4."""
    with (
        propagate_attributes(session_id=str(turn.conversation.id)),
        turn.trace.start_as_current_observation(name=name, as_type="tool", input=given) as span,
    ):
        yield span


@contextmanager
def _generation(
    turn: Turn, name: str, messages: Sequence[Mapping[str, object]], step: Step
) -> Generator[None]:
    with propagate_attributes(session_id=str(turn.conversation.id)):
        span = turn.trace.start_observation(
            name="step", as_type="generation", model=name, input=list(messages)
        )
    try:
        yield
    except Exception as error:
        _log(name, error)
        _ = span.update(level="ERROR", status_message=type(error).__name__)
        raise
    finally:
        _ = span.update(
            output=step.message,
            usage_details={"input": step.tokens_in, "output": step.tokens_out},
            cost_details={"total": step.usd},
        )
        _ = span.end()
