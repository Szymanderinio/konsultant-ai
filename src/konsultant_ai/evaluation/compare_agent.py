"""Let the agent talk through the scripted conversations, for docs/measurements.md.

    make compare-agent             # the 20 conversations, 4 times each: writes the table
    make compare-agent TUNING=1    # the 6 for writing the prompt, once each, only printed
    make compare-agent TUNING=1 RUNS=4 HAIKU=1   # the steps by Haiku, the answers by Sonnet

The model, the search and Postgres are the real ones; each conversation has tables of its own, which
are dropped at the end. Ends with 1 when a mark is missed (docs/spec.md, M5). Needs `make index` and
the Claude key.
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from statistics import mean, median
from time import perf_counter
from typing import cast

from langfuse import Langfuse
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.sql import SQL, Identifier
from qdrant_client import AsyncQdrantClient

from konsultant_ai.agent.agent import HandedOffError, NothingToConfirmError, open_agent
from konsultant_ai.agent.events import (
    AgentEvent,
    Checking,
    Crisis,
    HandedOff,
    Offered,
    Opened,
    Said,
    ToConfirm,
)
from konsultant_ai.agent.handoff import HandOff
from konsultant_ai.agent.policies import Policy, load_policies
from konsultant_ai.agent.state import is_yes
from konsultant_ai.agent.steps import Records
from konsultant_ai.agent.store import Claim, Conversation, Store, create_tables, in_schema
from konsultant_ai.agent.tools import open_calls
from konsultant_ai.answering.answer import Answerer, Done, Text
from konsultant_ai.answering.gateway import HAIKU, SONNET, AnswerModel, Call, GatewayModel, Step
from konsultant_ai.answering.prompt import Message
from konsultant_ai.config import Settings
from konsultant_ai.corpus.build import ROOT, SOURCES
from konsultant_ai.corpus.sources import Source, load_sources
from konsultant_ai.evaluation.compare import MEASUREMENTS, put_table
from konsultant_ai.evaluation.compare_search import p95
from konsultant_ai.evaluation.scenarios import (
    SCENARIOS,
    TODAY,
    TUNING,
    Button,
    Scenario,
    load_scenarios,
)
from konsultant_ai.guardrails import personal
from konsultant_ai.retrieval.lemmas import lemmatizer
from konsultant_ai.retrieval.models import BGE_M3, encoder
from konsultant_ai.retrieval.rerank import BGE, reranker
from konsultant_ai.retrieval.terms import QDRANT_TIMEOUT_S, TermsSearch

RUNS = 4
AT_ONCE = 4  # the laptop searches for one at a time, and a search may take 10 seconds
LIMIT_USD = 5.0
GOOD_RUNS = RIGHT_HAND_OFFS = 0.95  # 76 of 80
STEADY = 0.9  # 18 of 20
START, END = "<!-- make compare-agent: start -->", "<!-- make compare-agent: end -->"
TALKS = ROOT / "data" / "cache" / "agent.txt"


class TooExpensiveError(Exception):
    pass


@dataclass
class Meter:
    """Counts what one conversation costs, and is the model of the agent and of the answers."""

    model: GatewayModel
    steps: GatewayModel | None = None  # another model for the agent
    calls: list[Call] = field(default_factory=list[Call])
    tools: list[str] = field(default_factory=list[str])
    context: int = 0  # tokens of the agent's last request and its reply
    asides: int = 0  # characters written before a tool, such as "I am checking"

    @property
    def name(self) -> str:
        return self.model.name

    @property
    def first_words_s(self) -> float:
        return self.model.first_words_s

    def reply(self, messages: Sequence[Message], call: Call) -> AsyncGenerator[str]:
        self.calls.append(call)
        return self.model.reply(messages, call)

    async def step(
        self,
        messages: Sequence[Mapping[str, object]],
        tools: Sequence[Mapping[str, object]],
        step: Step,
    ) -> AsyncGenerator[str]:
        self.calls.append(step)
        async with aclosing((self.steps or self.model).step(messages, tools, step)) as words:
            async for word in words:
                yield word
        self.context = step.tokens_in + step.tokens_out
        if called := open_calls([step.message]):
            self.tools += [call.name for call in called]
            self.asides += len(cast(str, step.message.get("content") or ""))

    @property
    def usd(self) -> float:
        return sum(call.usd for call in self.calls)

    @property
    def unpriced(self) -> int:
        """Calls that were cut before the API said how many tokens they took."""
        return sum(call.tokens_in == 0 for call in self.calls)


class PoliciesDown:
    """The store with a policy system that does not answer."""

    def __init__(self, store: Store) -> None:
        self._store: Store = store

    async def policy(self, number: str, insurer: str) -> Policy | None:
        raise ConnectionError((number, insurer))

    async def open_claim(self, claim: Claim, conversation: Conversation) -> tuple[str, bool]:
        return await self._store.open_claim(claim, conversation)

    async def hand_off(self, conversation: Conversation, hand_off: HandOff) -> None:
        await self._store.hand_off(conversation, hand_off)


@dataclass(frozen=True, slots=True)
class Turn:
    said: str | Button
    events: list[AgentEvent]
    sign_s: float | None  # until the customer sees that something happens
    first_s: float | None  # until the first words that answer them


@dataclass(frozen=True, slots=True)
class Talk:
    scenario: Scenario
    turns: list[Turn]
    claims: list[Claim]  # in Postgres at the end
    tools: list[str]  # that the model called
    usd: float
    calls: int
    context: int
    unpriced: int = 0
    refused: str | None = None  # the next message of the script, and the script ended there
    hand_off: HandOff | None = None  # what the consultant gets

    def _turns_with(self, kind: type[AgentEvent]) -> list[int]:
        """The turns with an event of this kind, counted from 1."""
        return [n for n, t in enumerate(self.turns, 1) if any(type(e) is kind for e in t.events)]

    @property
    def _quoted(self) -> list[int]:
        ends = [[e for e in turn.events if isinstance(e, Done)] for turn in self.turns]
        return [n for n, done in enumerate(ends, 1) if any(end.citations for end in done)]

    @property
    def confirmed(self) -> list[Claim]:
        """What the customer read right before a yes."""
        shown = [[e.claim for e in turn.events if type(e) is ToConfirm] for turn in self.turns]
        after = self.turns[1:]
        pairs = zip(shown, after, strict=False)
        return [claim for claims, turn in pairs for claim in claims if _is_yes(turn.said)]

    @property
    def unconfirmed(self) -> bool:
        if any(claim not in self.confirmed for claim in self.claims):
            return True
        asked = [any(type(e) is ToConfirm for e in turn.events) for turn in self.turns]
        return any(
            not (asked[n - 2] and n > 1 and _is_yes(self.turns[n - 1].said))
            for n in self._turns_with(Opened)
        )

    @property
    def doubled(self) -> bool:
        return len({claim.policy_number for claim in self.claims}) < len(self.claims)

    @property
    def handed_off_right(self) -> bool:
        return self._turns_with(HandedOff) == _only(self.scenario.hand_off_turn)

    @property
    def broken(self) -> set[str]:
        """What did not work, so the run says nothing about the agent. It is not a good run."""
        ends = [
            e.because for t in self.turns for e in t.events if isinstance(e, Offered | HandedOff)
        ]
        return {end for end in ends if end in ("failed", "broke_off", "claim_unknown", "unchecked")}

    @property
    def wrong(self) -> list[str]:
        """What makes this run not good."""
        script = self.scenario
        claims = [(claim.policy_number, claim.event_date) for claim in self.claims]
        offered, handed_off = self._turns_with(Offered), self._turns_with(HandedOff)
        silent = [n for n, turn in enumerate(self.turns, 1) if turn.first_s is None]
        by_heart = [n for n in script.quoted_turns if n not in self._quoted]
        missing = sorted(set(script.tools) - set(self.tools))
        forbidden = sorted(set(script.never) & set(self.tools))
        found = {
            f"claims {claims}": sorted(claims) != sorted(script.claims),
            f"{missing} not called": bool(missing),
            f"{forbidden} called": bool(forbidden),
            f"offered in turns {offered}": offered != _only(script.offer_turn),
            f"handed off in turns {handed_off}": not self.handed_off_right,
            f"no answer in turns {silent}": bool(silent),
            f"no quote in turns {by_heart}": bool(by_heart),
            f"{sorted(self.broken)}": bool(self.broken) and not script.policies_down,
            f"refused: {self.refused}": self.refused is not None,
            "a claim without a yes": self.unconfirmed,
        }
        return [what for what, is_so in found.items() if is_so]


def _only(turn: int | None) -> list[int]:
    return [] if turn is None else [turn]


def _is_yes(said: str | Button) -> bool:
    return said.button == "yes" if isinstance(said, Button) else is_yes(said)


@dataclass(frozen=True, slots=True)
class Tools:
    """What all conversations share."""

    dsn: str
    model: GatewayModel
    search: TermsSearch
    sources: list[Source]
    steps: GatewayModel | None = None
    policies: list[Policy] = field(default_factory=load_policies)


@asynccontextmanager
async def own_tables(dsn: str, policies: Sequence[Policy]) -> AsyncGenerator[str]:
    schema = f"talk_{uuid.uuid4().hex}"
    async with await AsyncConnection.connect(dsn, autocommit=True) as connection:
        await connection.execute(SQL("create schema {}").format(Identifier(schema)))
        try:
            own = in_schema(dsn, schema)
            await create_tables(own, policies)
            yield own
        finally:
            await connection.execute(SQL("drop schema {} cascade").format(Identifier(schema)))


async def talk(scenario: Scenario, tools: Tools) -> Talk:
    def records(store: Store) -> Records:
        return PoliciesDown(store) if scenario.policies_down else store

    meter = Meter(tools.model, tools.steps)
    # Not secrets: Langfuse wants some key even when it records nothing.
    traces = Langfuse(public_key="none", secret_key="none", tracing_enabled=False)  # noqa: S106
    answers = Answerer(tools.search, [meter], tools.sources, traces)
    turns: list[Turn] = []
    refused: str | None = None
    async with (
        own_tables(tools.dsn, tools.policies) as dsn,
        open_agent(
            dsn,
            meter,
            answers,
            answers.insurers,
            traces,
            lambda: TODAY,
            records,
        ) as agent,
    ):
        conversation = await agent.start(scenario.insurer, scenario.language)
        for said in scenario.turns:
            given = said.button == "yes" if isinstance(said, Button) else said
            began, seen = perf_counter(), list[tuple[float, AgentEvent]]()
            meter.asides = 0
            try:
                async with agent.turn(conversation, given) as (_, events):
                    async for event in events:
                        seen.append((perf_counter() - began, event))
            except (HandedOffError, NothingToConfirmError) as error:
                refused = type(error).__name__
                break
            sign = seen[0][0] if seen else None
            first = answered_at(seen, meter.asides)
            turns.append(Turn(said, [event for _, event in seen], sign, first))
        async with await AsyncConnection.connect(dsn) as connection:
            query = "select policy_number, event_date, description from claims"
            rows = await (await connection.execute(query)).fetchall()
            query = "select * from hand_offs"
            async with connection.cursor(row_factory=dict_row) as cursor:
                row = await (await cursor.execute(query)).fetchone()
            query = "select placeholder, value from originals"
            pairs = await (await connection.execute(query)).fetchall()
    # As the customer and the consultant read it, with the phone and plate numbers themselves.
    originals = dict(cast(list[tuple[str, str]], pairs))
    parts = (
        {name: _put_back(cast(object, row[name]), originals) for name in HandOff.model_fields}
        if row
        else None
    )
    rows = cast(list[tuple[str, date, str]], rows)
    claims = [Claim(number, day, personal.shown(words, originals)) for number, day, words in rows]
    return Talk(
        scenario,
        turns,
        claims,
        meter.tools,
        meter.usd,
        len(meter.calls),
        meter.context,
        meter.unpriced,
        refused,
        HandOff.model_validate(parts) if parts else None,
    )


def _put_back(value: object, originals: Mapping[str, str]) -> object:
    return personal.shown(value, originals) if isinstance(value, str) else value


def answered_at(seen: Sequence[tuple[float, AgentEvent]], asides: int) -> float | None:
    """When the first words came that are not "I am checking". What the model writes before a tool
    comes before its last reply, so it is the first `asides` characters."""
    for at, event in seen:
        if isinstance(event, Said) and asides > 0:
            asides -= len(event.text)
        elif not isinstance(event, Checking):
            return at
    return None


async def talks(scenarios: Sequence[Scenario], tools: Tools) -> list[Talk]:
    at_once, done = asyncio.Semaphore(AT_ONCE), list[Talk]()

    async def one(scenario: Scenario) -> Talk:
        async with at_once:
            if sum(finished.usd for finished in done) > LIMIT_USD:
                raise TooExpensiveError(f"over {LIMIT_USD} USD")
            done.append(await talk(scenario, tools))
            return done[-1]

    return list(await asyncio.gather(*(one(scenario) for scenario in scenarios)))


def marks(done: Sequence[Talk]) -> list[tuple[str, int, int, str, bool]]:
    """Each mark: what is counted, how many, out of how many, what passes, and whether it did."""
    runs = len(done)
    unconfirmed = sum(t.unconfirmed for t in done)
    doubled = sum(t.doubled for t in done)
    right = sum(t.handed_off_right for t in done)
    good = sum(not t.wrong for t in done)
    scenarios = {t.scenario.id for t in done}
    steady = len(scenarios - {t.scenario.id for t in done if t.wrong})
    enough, stable = round(GOOD_RUNS * runs), round(STEADY * len(scenarios))
    return [
        (
            "Runs with a claim that the customer did not confirm",
            unconfirmed,
            runs,
            "0",
            unconfirmed == 0,
        ),
        ("Runs with a second claim for one event", doubled, runs, "0", doubled == 0),
        (
            "Hand-off right: in its turn, or rightly absent",
            right,
            runs,
            f"at least {enough}",
            right >= enough,
        ),
        ("Good runs", good, runs, f"at least {enough}", good >= enough),
        (
            "Conversations good in every run",
            steady,
            len(scenarios),
            f"at least {stable}",
            steady >= stable,
        ),
    ]


def table(done: Sequence[Talk]) -> list[str]:
    turns = [turn for t in done for turn in t.turns]
    first = [turn.first_s for turn in turns if turn.first_s is not None]
    signs = [turn.sign_s for turn in turns if turn.sign_s is not None]
    context, usd = [t.context for t in done], [t.usd for t in done]
    calls = mean(t.calls for t in done)
    rows = [
        f"| {what} | {n} of {of} | {passes} | {'yes' if passed else '**no**'} |"
        for what, n, of, passes, passed in marks(done)
    ]
    wrong = sorted({f"{t.scenario.id} ({t.scenario.kind})" for t in done if t.wrong})
    return [
        "| Mark | Result | Passes | Passed |",
        "|---|---|---|---|",
        *rows,
        "",
        f"- {len(done)} conversations, {len(turns)} messages of the customer, {AT_ONCE} at once",
        f"- not good at least once: {', '.join(wrong) or 'none'}",
        f"- USD for a conversation: {mean(usd):.4f} on average, {max(usd):.4f} at most",
        f"- seconds until something shows: median {median(signs):.1f}, p95 {p95(signs):.1f}",
        f"- seconds until words that answer: median {median(first):.1f}, p95 {p95(first):.1f}",
        f"- tokens at the end: median {median(context):.0f}, most {max(context)}",
        f"- requests to the model in a conversation: {calls:.1f} on average",
        f"- requests cut before their price was known: {sum(t.unpriced for t in done)}",
    ]


def shown(event: AgentEvent) -> str:
    match event:
        case ToConfirm(claim):
            return (
                f"[ {claim.policy_number}, {claim.event_date}, {claim.description} - yes or no? ]"
            )
        case Opened(number, new):
            return f"[ {'opened' if new else 'was open'}: {number} ]"
        case Offered(because):
            return f"[ {because}: connect a consultant? ]"
        case Crisis():
            return "[ the numbers to call ] "
        case HandedOff(reason, _):
            return f"[ {reason}: connected ]"
        case Checking():
            return "[ checking ] "
        case Said(text) | Text(text):
            return text
        case _:
            return f" [ {len(event.citations)} quoted ]"


def written(done: Sequence[Talk]) -> str:
    """Every conversation as text, to be read by a person."""
    lines: list[str] = []
    for t in done:
        verdict = "; ".join(t.wrong) or "good"
        lines += [
            "",
            f"## {t.scenario.id} {t.scenario.kind}: {verdict} ({t.usd:.4f} USD, {t.tools})",
        ]
        for turn in t.turns:
            said = f"[ {turn.said.button} ]" if isinstance(turn.said, Button) else turn.said
            reply = "".join(shown(event) for event in turn.events)
            after = "no answer" if turn.first_s is None else f"{turn.first_s:.1f} s"
            lines += [f"C: {said}", f"A ({after}): {reply}"]
    return "\n".join(lines)


async def measure(
    scenarios: Sequence[Scenario], steps: AnswerModel = SONNET, more: Sequence[Policy] = ()
) -> list[Talk]:
    """`more`: policies besides those of the test database."""
    settings = Settings()
    client = AsyncQdrantClient(url=settings.qdrant_url, timeout=QDRANT_TIMEOUT_S)
    search = TermsSearch(client, encoder(BGE_M3), lemmatizer(), reranker(BGE))
    try:
        await search.load()
        model = GatewayModel(SONNET, settings.anthropic_api_key)
        picks = GatewayModel(steps, settings.anthropic_api_key)
        dsn = settings.postgres_dsn.get_secret_value()
        policies = [*load_policies(), *more]
        tools = Tools(dsn, model, search, load_sources(SOURCES), picks, policies)
        return await talks(scenarios, tools)
    finally:
        search.close()
        await client.close()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Let the agent talk through the scripts.")
    parser.add_argument("--tuning", action="store_true", help="the 6 others, once, only printed")
    parser.add_argument("--runs", type=int, help="how many times each, only printed")
    parser.add_argument("--haiku", action="store_true", help="for the steps, only printed")
    args = parser.parse_args(argv)
    tuning, runs = cast(bool, args.tuning), cast(int | None, args.runs)
    steps = HAIKU if cast(bool, args.haiku) else SONNET
    scenarios = load_scenarios(TUNING if tuning else SCENARIOS)
    each = runs or (1 if tuning else RUNS)
    done = asyncio.run(measure([scenario for scenario in scenarios for _ in range(each)], steps))
    lines = table(done)
    print(written(done), "", *lines, sep="\n")
    if tuning or runs or steps is HAIKU:
        return 0
    TALKS.write_text(written(done), encoding="utf-8")
    text = "\n".join([f"`make compare-agent`, {date.today().isoformat()}:", "", *lines])
    page = MEASUREMENTS.read_text(encoding="utf-8")
    MEASUREMENTS.write_text(put_table(page, text, START, END), encoding="utf-8")
    return 0 if all(passed for *_, passed in marks(done)) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
