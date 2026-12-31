# 0020 The model chooses the step, code guards the claim and the hand-off

## Status

Accepted (2026-12-29): the owner chose the answer step of M4 behind the tool, a yes by button or by the single word,
three further rules for a consultant (anger leads to an offer, a second failure in a row and a second offer in a row
connect), marks stricter than proposed (76 of 80 good runs and 18 of 20 scenarios, not 72 and 16) and Sonnet 5.6 for
the steps, after reading the first measurements and what they do not show. The numbers under Evidence were measured again
later that day, with the finished agent: one reason against Haiku for the steps is gone since.

## Context

M5 turns the answering service into an agent with four tools, a saved conversation, a claim that needs the
customer's yes, and a hand-off to a consultant (docs/spec.md). Open: who writes the answers about cover, who
guarantees the yes, what starts a hand-off, and how the context stays small.

How large systems do it, read on 2026-12-29:

- **Answers from knowledge are a step of their own.** In Zendesk's
  [default procedure](https://support.zendesk.com/hc/en-us/articles/10448933203994-Customizing-the-Knowledge-reply-in-an-AI-agent-with-agentic-AI)
  a search block has two exits: "When knowledge is found, the AI agent sends an AI-generative answer to the
  customer", otherwise the default reply. [Intercom](https://www.intercom.com/help/en/articles/7120684-fin-ai-agent-explained)
  lists separate models for reranking, for the summary and for "when to escalate to humans".
- **A yes before what is hard to undo, none for reads.** Intercom:
  ["Reserve a confirmation step for right before a data connector call that takes an action that's hard to undo"](https://www.intercom.com/help/en/articles/13459811-how-to-write-instructions-in-fin-procedures).
  Salesforce's [sample](https://raw.githubusercontent.com/trailheadapps/agent-script-recipes/main/force-app/main/04_architecturalPatterns/safetyAndGuardrails/aiAuthoringBundles/SafetyAndGuardrails/SafetyAndGuardrails.agent)
  gates the action with a variable in code: `@variables.user_confirmed_deletion == True`.
- **Hand-off.** Intercom connects at once on a clear request, offers first on a weaker signal such as anger, and
  [does not offer twice in a row](https://www.intercom.com/help/en/articles/12396892-manage-fin-ai-agent-s-escalation-guidance-and-rules).
  Salesforce counts failures in code, `failed_attempts > 1`, because it
  ["makes the handoff rule explicit and testable"](https://raw.githubusercontent.com/trailheadapps/agent-script-recipes/main/force-app/main/04_architecturalPatterns/escalationPatterns/README.md).
  Zendesk's example counts empty searches and escalates above 2. Amazon Connect adds
  ["Multiple tools fail or return errors repeatedly"](https://docs.aws.amazon.com/connect/latest/adminguide/agentic-self-service.html).
- **Summary.** Amazon Connect's sample tool on the same page requires a reason from a list, a summary of what was
  asked, attempted and why, at most 500 characters, the customer's intent and the sentiment.

Limits of the parts:

- LangGraph restarts a node from its beginning after `interrupt`
  ([docs](https://docs.langchain.com/oss/python/langgraph/interrupts.md)). Who owns a thread and what happens to a
  second message during a run are features of its [Agent Server](https://docs.langchain.com/langsmith/double-texting.md),
  not of the library.
- Sonnet 5.6 takes only `tool_choice` `auto` or `none`
  ([docs](https://platform.claude.com/docs/en/models/sonnet-5-6/migration-guide)), so code cannot force a tool.
- Its thinking blocks are bound to everything before them
  ([docs](https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks)).

## Decision

1. **Loop.** A LangGraph graph with LiteLLM called directly in the node `model`. Nodes: `enter` (the customer's
   message), `model`, `reads` (`search_terms`, `check_policy`), `draft` (checks the data of a claim), `confirm` (only
   `interrupt`), `open_claim` (only the effect), `hand_off`.
2. **Answers about cover** come from the M4 step behind `search_terms`: its own call, sentence numbers, quote put in
   by code, streamed to the customer. The agent gets back the answer that the customer read, not the passages. While the
   search runs, the customer sees that the terms are being checked.
3. **State.** Only dicts, lists and strings: an append-only list of messages as LiteLLM returned them, two counters
   (empty answers in a row, failures of each part since it last worked), whether the last turn offered a consultant,
   the claim draft, the facts for the summary. No `add_messages`: it rewrites the message format. System prompt and
   tool list are stored with the conversation and do not change in it; the date of today comes with each message of the customer.
4. **Conversation.** Our table `conversations` has the id (random UUID made by the server), the insurer, the language
   and the creation time; a row in `hand_offs` closes it. The endpoint locks its row (`for no key update nowait`;
   taken: 409), reads the graph state, and only then resumes a waiting graph or sends new input. `AsyncPostgresSaver` on a pool,
   `durability="sync"`, and no Python types are built from a saved conversation (`open_saver`). A command creates the
   tables, not the start of the service.
5. **Claim.** The model only asks for it. Code checks the policy and the date and shows both with the description. The
   yes is a button (a field of the request) or a message that is only "tak" or "yes"; "tak, ale data jest zła" is not
   one. It counts only right after the data was sent to the customer: when a failure came between, the data is shown
   again (table `sent_claims`). Any other message cancels the draft: the tool result says so, and the message goes on
   in the same turn. Three things together make one claim: the lock on the conversation (two answers at the same
   moment), the note that the data was sent (a yes to something else) and a unique key on policy and event date (a step
   that runs again, another conversation).
6. **Hand-off.** The model calls `hand_off` with what it saw: the customer asked, is upset, or wants something out of
   scope. Code decides: asked, connect at once; the other two, offer first. Code connects by itself after the
   second empty answer in a row, the second failure, a second offer in a row and at the limit of point 8.
7. **Summary.** The model writes what the customer wants and at most 500 characters. Code adds the reason, the policy
   number, the claim number, the tools that ran and what failed. In two trial runs the model chose a wrong reason
   from a list, so a reason that code knows is never the model's. Without a reply of the model the hand-off goes
   without its two texts.
8. **Token budget.** Nothing is cut from the history. The passages never enter it (point 2). At 10,000 tokens or 30
   customer messages the conversation goes to a consultant with a summary.
9. **LiteLLM 1.114.3** instead of 1.114.2, before the first loop. It stays when `make compare-answers` gives Sonnet at
   least 131 of 137 good replies (134 on 2026-12-28; one question changed its mark over three runs, decision 0019; 3 fewer
   is the room we leave, not a computed limit). Otherwise 1.114.2 stays and the order of the blocks is mended by us.
   Result, 2026-12-29: 133, so 1.114.3 stays. The one lost question (q110) changed its mark in decision 0019 too.
   **1.116.0** (2027-01-01) knows Claude Sonnet 5.6, so the entry that we copied from Sonnet 5.5 goes. Written before the run: it stays when all
   tests are green, `make gate` passes (at least 19 of 20, decision 0021), and in
   `experiments/agent_history.py` the API takes a conversation whose older part is as it was.

## Evidence

Measured on 2026-12-29 with Sonnet 5.6, effort low, on conversations written by the author of this decision. They are
few: they show that a thing works or breaks, not how often the agent is right. The first numbers, counted with stubs of
the tools, said the same but for one: there Haiku wrote to a Polish customer in English in 4 of 8 conversations, and with
the finished prompt in 0 of 24.

**The answer step behind the tool, or the passages in the conversation.** The same two messages of a customer ("is my
policy valid and how many days do I have", "and if I am late"), three times each way, `experiments/agent_history.py`:

| Way | tokens at the end | USD, mean |
|---|---|---|
| Passages in the conversation | 9,872 to 14,279 | 0.073 |
| M4 step behind the tool | 2,420 to 2,451 | 0.042 |

**One call for the step and the answer** (`tools` and `response_format` together) is accepted by the API too. It would
need its own check of the quote and its own run on the 137 questions; the step of M4 has both.

**Two yeses at once,** Postgres, 20 pairs per way, `experiments/two_yeses.py`:

| Way | step ran | claims without a unique key | claims with it |
|---|---|---|---|
| `interrupt` alone | 40 | 40 | 20 |
| a lock on the row of the conversation and a look at the state | 20 | 20 | 20 |

**Changed history.** One conversation with tools, 2 of its messages with thinking after the first turn, and one
more message. What the API says, `experiments/agent_history.py`:

| Change | API |
|---|---|
| none | 200 |
| first turn cut | 400 |
| one tool result shortened | 400 |
| system prompt changed | 400 |
| first turn cut and all thinking removed | 200 |
| only a summary sent | 200 |

A cut goes through when nothing that stays has thinking in it: the model does not think in every reply, so such a fault
would show only sometimes.

**LiteLLM.** 1.114.2 sends `thinking, text, thinking, tool_use` back in another order, and 1.114.3 keeps it:
`uv run --with litellm==1.114.2 pytest tests/unit/test_gateway.py` fails on that test. 1.114.3 is the smallest step
with the fix.

**Haiku 5.5 for choosing the step,** the answers still by Sonnet: the 6 conversations for tuning, 4 times each,
`make compare-agent TUNING=1 RUNS=4`, for Haiku with `HAIKU=1`:

| Model of the steps | good runs | USD per conversation |
|---|---|---|
| Sonnet 5.6 | 24 of 24 | 0.018 |
| Haiku 5.5 | 21 of 24 | 0.009 |

Twice Haiku offered a consultant in its own words instead of calling the tool, so code did not know of the offer; the
third bad run was an answer of Sonnet. The prompt was written on these 6 conversations with Sonnet, so the comparison
favours Sonnet, and three runs of 24 prove nothing yet.

## Alternatives

- Passages in the conversation: the agent can use them again in a follow-up, for a higher price and
  several times the tokens in the example above. The check of the quote would have to be built into every reply of the agent.
- The prebuilt agent of LangChain: it needs LangChain's message format; the project's gateway, breaker and prices
  are on LiteLLM.
- Our own loop without LangGraph: fewer packages (LangGraph adds 19 to the lock); we would write the saved state and
  the pause ourselves. The spec names LangGraph.
- Confirmation in the prompt, as in most of Intercom's
  [templates](https://www.intercom.com/help/en/articles/9909996-use-data-connector-templates): it can be missed, and
  the same page lists templates without it.
- An advisory lock instead of the one on the row: the row also answers whether the conversation exists.
- Compaction by the API: its threshold is
  [at least 50,000 tokens](https://platform.claude.com/docs/en/build-with-claude/compaction-threshold).
- Haiku 5.5 for the steps: see the evidence.

## Consequences

- One place writes about cover, with its quote. That the agent adds nothing about cover in its own words is asked for in
  its prompt and checked by no code; the words are read after a run. The judge of M6 cannot score them: it compares an answer
  with its quotes.
- The agent does not see the passages, so a follow-up such as "and what does point 3 mean?" needs a new search.
- Every question waits for the pick of the tool before the M4 call starts.
- The row lock holds one database connection for the whole turn, model calls included. The pool size limits how many
  customers are served at once. A lease with an expiry time would free it; not measured.
- Two real events on one day on one policy count as one claim. For the second the customer reads the number of the
  first, and that a consultant can take another event.
- A release that changes the prompt or the tools must leave running conversations on their stored copy.
- The random id is the only protection of a conversation: the project has no accounts.
- `langgraph` 1.3.6 (MIT, 47,000 stars, 62.7 million downloads from PyPI in the last month, read on 2026-12-29),
  `langgraph-checkpoint-postgres` 3.3.0 and `psycopg-pool` become dependencies: 19 new packages, installed and imported on
  Python 3.14. The two others that we looked at, the OpenAI Agents SDK and Pydantic AI, have 17.6 and 6.2 million
  downloads. Version 3.3.1 of the checkpointer came out on the morning of this decision, so the one before it is locked.

## What we do not know

- How often the agent chooses the right tool, and when the customer sees the first words: `make compare-agent`,
  [`measurements.md`](../measurements.md).
- Whether anger is recognised reliably in Polish. One scenario will not show it.
- Whether 10,000 tokens or 30 messages is the right limit: no conversation of ours came near. No source for it.
- How the row lock behaves with many customers at once.
- Whether 76 of 80 and 18 of 20 are the right marks: 95% for the hand-off is from
  [Anthropic's guide](https://platform.claude.com/docs/en/about-claude/use-case-guides/customer-support-chat), the others
  have no source. Four runs of one conversation is the practice of [tau2-bench](https://arxiv.org/html/2506.07982).
- How long conversations may be kept. No legal source was read; `aprune` and our creation date make deleting possible.

## Not built

The consultant's side: a hand-off is a row in `hand_offs`, and nothing reads it yet. Migrations of the tables (a command
creates them), a backup model for the steps of the agent (a failure offers a person), accounts, approval by an employee, a simulated customer, parallel agents, compaction, resuming after a hand-off.
