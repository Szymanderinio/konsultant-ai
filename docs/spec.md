# Spec

## Product

A first-line assistant for a motor insurer's customer service, in Polish. A customer asks about their
cover (OC, AC, assistance); the assistant answers from the insurer's public policy terms (OWU) **with a
citation**, or hands the case to a human consultant with a structured summary, so the consultant does
not have to ask again.

What makes it worth showing:

- It refuses to answer without a source: 15 questions the OWU do not answer measure hallucination.
- Polish inflection in retrieval is measured, not assumed (BM25 with and without lemmatisation).
- The hand-off is scored: would the consultant need to ask the customer again?
- Cost and latency per conversation sit next to quality.

## Non-goals

- A chat UI presented as a product (a demo page is fine, labelled as one).
- Training or fine-tuning; conclusions from synthetic data evaluated on the same synthetic data.
- Claims from a 2-point difference on 100 questions: that is noise.
- Breadth for its own sake: each milestone answers one question with one table.

## Ground rules

- **Data:** OWU PDFs are public but not ours: they stay out of git (`data/raw/`), and the repo holds
  their URLs and a download script. Customer data in tests is synthetic, with valid checksums.
- **Costs:** every run that is paid starts after the user approved a written estimate (`CLAUDE.md`, rule 7).
  Budgets: GPU at most 20 USD (prepaid credit); Claude API 20 USD from 2027-01-01 to the end of the project,
  and the owner can pay no more. Used so far: about 0.55 USD on 2027-01-01, an estimate (the two runs of M8 through the service).
- **Models:** each model id below was checked on Hugging Face on 2026-12-21 (exists; gate; license).
  A gated model is noted; a non-commercial or copyleft license is noted where it constrains use.

## Milestones and acceptance criteria

Each criterion is a command that passes or fails, or a table produced by a script in the repo; the
few that need a person say "(manual)" and name their evidence. Criteria of a milestone that has not
started are a draft: its first step turns them into commands. Progress is tracked in
[`status.md`](status.md).

### M0 Foundation

- `make ci` passes; `make test-integration` passes against `make up`.
- `GET /health/live` is 200 with every dependency down; `GET /health/ready` is 503 naming the failing
  dependency, within the probe deadline, with no error text leaking.
- Guardrails refuse the common forms of `git add -A`, force pushes, skipped or disabled git hooks,
  printing `.env` and AI attribution; `make test` covers each refused and allowed case.

### M1 Corpus and golden set

- `data/sources.toml` lists 5–8 public OWU (OC, AC, assistance) with URL and SHA-256 (committed).
  `make corpus` downloads them to `data/raw/`, checks the hashes and converts them with Docling to
  JSON and Markdown in `data/converted/`; both folders are git-ignored (the documents are not ours).
- `eval/golden.jsonl`: 137 items: 107 answerable questions in Polish (6 about tables and 41 about
  variants, added in M3), 15 answerable in English, 15 in Polish that the OWU do not answer. Each answerable item
  has document, page, a verbatim quote and a reference answer; no chunk ids (every chunking strategy
  cuts differently).
- `make test` checks the golden-set schema and counts (runs in CI). A test marked `corpus` checks that
  every quote occurs in its converted document; it runs locally after `make corpus`
  (`make test-corpus`), since CI has no corpus.
- (manual) The 90 items of M1 were drafted with an LLM and reviewed item by item by independent review passes, with the
  person deciding what the reviews cannot (decision 0008); `eval/README.md` records the model, the
  cost and what each pass changed. The drafting model and its cost estimate are a decision
  record before the run.

### M2 Chunking and embeddings

- `make test` checks recall@k, MRR and nDCG@k on hand-computed cases and against a library.
- Three chunkers (by size, by paragraph, by heading), chunks of at most 450 tokens with an overlap of
  90 (decision 0010). A chunk is a hit when it contains the whole quote; a quote that a chunker cuts
  is a miss. `make test-corpus` checks that no chunk is over 450 tokens and that every quote is
  whole in a chunk.
- Models: `intfloat/multilingual-e5-large` (MIT; `query:` / `passage:` prefixes), `BAAI/bge-m3`
  (MIT), `Qwen/Qwen3-Embedding-0.6B` (Apache-2.0; instruction on the query only).
- One script in the repo writes the 3 models × 3 chunkers table: recall@5, MRR and nDCG@5 on the 122
  answerable questions, searched within the insurer's scope (decision 0008), Polish and English apart.

### M3 Hybrid search and reranking

Search code for M4 to use and a comparison of its variants; the service does not change yet.

- `make test-corpus`: tables are in the chunks, every row with its column names and each table under the
  sentence that announces it (decision 0012); the Polish model gives a question and the terms the same
  words (decision 0013).
- `make test-corpus`: chunks cut by heading start with the title of their own chapter (decision 0010): every
  chunk of Allianz assistance § 10–12, and the three chapters whose title used to name a subsection.
- `make test`: the words for BM25, with "§ 13" as one word; the reranking order on small cases worked out by
  hand; the comparison on tiny documents.
- `make test-integration`: chunks go into Qdrant with their vectors and words, a search returns them, two lists
  are joined as worked out by hand, and
  a question about one insurer never gets a chunk of another.
- `make compare-search` writes a second table to `docs/measurements.md` for the 122 answerable questions,
  bge-m3 cut by heading: dense → hybrid → + reranker, with recall@5, MRR, p95, and the OC statute apart
  from the insurers' terms.
  - Beside the vectors: BM25 on raw text and on spaCy `pl_core_news_sm` lemmas. Sparse vectors from bge-m3 were
    measured and removed (decision 0017).
  - Fusion: RRF with k=2, computed by us (equal points, decision 0017), and DBSF in Qdrant.
  - Rerankers: `BAAI/bge-reranker-v2-m3` and `Qwen/Qwen3-Reranker-0.6B`, the first 20 candidates → 5.
  - p95: one question at a time from its text to the 5 chunks, models loaded, on the owner's Mac (M3 Pro).
- The overlap is measured again on the search that decision 0017 chose, and 90 stays unless 0 or 180 is better
  with p < 0.05 (decision 0010): `experiments/search_settings.py overlap`.
- What computes each list: the Qdrant client and BM25 are decision 0014. What the service uses is decision 0017:
  by meaning + BM25 on lemmas, RRF, `bge-reranker-v2-m3`.

### M4 Answering service

- `make index` builds the index that stays; while it runs, the old one answers (decision 0018).
- `make test-integration`: `TermsSearch` gives the five chunks for a question in the way of decision 0017: 50 by
  meaning and 50 by words → 20 → reranker → 5. The models stay off the event loop.
- `make test-corpus`: a chunk knows the page of every place in its text, and the quotes of all 122 answerable
  questions get the page that the golden set names.
- The model that writes the answer reads the `variant` of each chunk (decision 0010). A question that needs a
  sentence marked as `disputed` in `data/sources.toml` gets no answer but the offer of a consultant: the terms contradict themselves, as on
  the hired car after an accident in Allianz assistance "Plus" (decision 0012).
- An async endpoint streams tokens over SSE; every model call sits under `asyncio.timeout`;
  a client disconnect cancels the work, except a model already running in a thread: its result is dropped.
- The customer reads short, full sentences in plain language, in the second person ("zgłoś", not "klient
  zgłasza"), never a pasted clause. The document, the page and the exact quote are shown under the
  answer, so the customer or a test can check it.
- Without a quote from the retrieved text there is no answer: the assistant says that it does not find one in the
  terms and asks whether to connect the customer with a consultant. It never turns silence of the terms into "not covered".
- LiteLLM (version pinned with hashes) calls the model. Our own loop can ask a second model while the customer has seen
  nothing, and leaves a failing one alone for a while (decision 0019). There is no second one today: when Claude fails, the
  customer is offered a consultant (decision 0023). Langfuse
  keeps a trace of every answer.
- Output: `make compare-answers`: good answers, time to the first words, p95, cost per question.

### M5 Agent

- LangGraph with four tools: `search_terms`, `check_policy` (test database), `open_claim`
  (idempotent), `hand_off`; checkpointer in Postgres; `interrupt` before effects (decision 0020).
- The assistant asks before it hands off. It connects at once when the customer asks for a person, when it
  has no answer twice in a row, at the second failure (a failure counts until the same part works again), and
  instead of a second offer in a row, which after a threat is the third (decision 0026).
- `make compare-answers` for Sonnet after the upgrade of LiteLLM: at least 131 of 137 good (134 before).

`make test-integration`, real Postgres and scripted replies of the model:

- No claim without a yes: after a no, after another message ("tak, ale data jest zła" too) and after no reply the
  table of claims is empty. The saved claim equals the data shown in the question.
- 20 pairs of a yes sent at the same moment: the claim node runs 20 times, 20 claims, and the second request of a
  pair gets 409. A second claim for the same policy and day gets the number of the first.
- A yes to an unknown conversation gives 404, to one that does not wait 409, and nothing runs.
- The conversation survives a restart: a new process with a new pool takes the yes, 1 claim, the same history.
- The customer asks for a person: connected in the same turn, no question first. A plain yes to the offer, the second
  empty search in a row, the second failure and the second offer in a row (after a threat: the third, or a second threat) connect by
  code, whatever the model writes.
- `search_terms` and `check_policy` never ask for a yes.

`make test`:

- The history only grows: each request to the model starts with the whole previous one, byte for byte. A reply
  `thinking, text, thinking, tool_use` goes back in the same order.
- The hand-off has a fixed shape: the policy, the claim, the tools that ran and failed come from code, and the reason
  too, except that the customer asked for a person: the model reads that, and code a plain yes to the offer. What the customer wants and a summary of at
  most 500 characters come from the model.
- Token budget: from 10,000 tokens or 30 messages of the customer on, the next message leads to a hand-off with a
  summary; nothing is cut from the history.

Text about cover should reach the customer only from `answering/`, with its quote. The prompt asks for it, and no code
checks the agent's own words: they are read in `data/cache/agent.txt`. The judge of M6 cannot score them, because it
compares an answer with its quotes.

`make compare-agent`: the 20 conversations of `eval/scenarios.jsonl`, 4 runs each, with the real model and search. The
table goes to `docs/measurements.md`; the script ends with 1 when a mark is missed. The scenarios and the marks are committed before
the prompt of the agent; the prompt is written on `eval/scenarios-tuning.jsonl`, and is not run on the 20 before the
measured run. Its author knew the 20: two rules meet a case that only they have (s19, s20).

| Mark | Pass |
|---|---|
| Runs with a claim that the customer did not confirm | 0 of 80 |
| Runs with a second claim for one event | 0 of 80 |
| Hand-off right: in its turn, or rightly absent | at least 76 of 80 |
| Good runs | at least 76 of 80 |
| Scenarios good in all 4 runs | at least 18 of 20 |

A run is good when the claims at the end are the expected ones, every required tool was called and no forbidden one, and
the hand-off and the offer came in the expected turn or rightly did not come. Each message about the terms must get an
answer with a quote (added on 2026-12-29 at the owner's reading of the scripts, before the first run). A claim without a
yes makes it bad too. A run in which the search, the model or the store broke, a message was refused or a turn had no
answer is not good (added on 2026-12-29, before the first run). The order of the reads, their number and the words are
printed for reading, not scored.

### M6 Evaluation

- An LLM judge with a rubric, from a different model family than the generator, calibrated against
  30 labels; agreement reported. They were to be a person's: the owner read 8 and took the mark of most of ten Claude agents
  for 22 (2026-12-30).
- Metrics: hallucination on unanswerable questions, hand-off quality, cost and latency per conversation. Whether the words
  of an answer say what its quote says was a part of M6 and is in M9 now (the owner, 2026-12-30): the judge needs a second exam first.
- A CI regression gate on 10–20 examples, run by label; large runs through the Batch API.

**The judge** reads a question, its answer, and the quotes with the variant above them, and says good or bad, with a reason. Bad: the
answer changes a number, a date, a condition or who has to act, or it adds or leaves out something that changes what the
customer gets or has to do, even when the other passages say so. A small addition that changes neither is not bad (the
owner, after the first 15 labels and before the exam). Length, tone and language do not count. Agreed with the owner on
2026-12-29, before any label:

- The owner decides the labels of 45 answers that the service's models gave to the golden set: 27 of Bielik 7B, 9 of Haiku, 9 of Sonnet,
  drawn with a fixed seed, one answer to a question. Bielik has the most because it errs the most. The page on which they are labelled does not name the model, and the judge is not told it.
- 15 (9, 3, 3) are for the rubric and for choosing the judge. The other 30 are the exam: the judge reads them once, after
  the rubric, the model and its settings are committed.
- The judge is of another family than Claude and Bielik, which wrote the answers.

| Mark, on the 30 | Pass |
|---|---|
| Cohen's kappa with the labels | at least 0.61 ([Chrome](https://developer.chrome.com/docs/ai/evals/expert-judge)) |
| Bad answers that the judge calls good | at most 1 |

**The choice of the judge,** written on 2026-12-30 before any candidate read an answer. Candidates run on the laptop in
Ollama, have the Apache 2.0 licence ([Qwen](https://huggingface.co/Qwen/Qwen3.5-9B),
[Gemma](https://huggingface.co/google/gemma-4-12B-it)) and are of another family: Qwen 3.5 9B (6.6 GB) and Gemma 4 12B (8.0 GB), each
without thinking and with it. Every candidate gets the same rubric and three sets (`make judge`):

| Set | What it shows | Fit |
|---|---|---|
| The 15 labelled answers | agrees with the owner | kappa at least 0.61, at most 1 bad called good |
| The same 15 with a polite sentence before and after | length and tone do not count | at most 1 mark changes |
| 20 reference answers with one number changed, drawn with a fixed seed, none from the 45 | reads the numbers | at most 1 called good |

- Of the fit ones the judge is the one with the fewest bad answers called good on the three sets, then with the higher
  kappa, then the faster one.
- An answer without a mark counts as bad. This was added after the two candidates without thinking had run, which gave a
  mark every time, and before the first mark of the other two.
- When none is fit, the rubric may change, at most three times; every round is reported. After that the owner decides
  about a paid model of another family.

Result: one candidate is fit, Gemma 4 12B with thinking, so the rubric stays as it was in the first round
([`measurements.md`](measurements.md)).

**The words about what is left out,** written on 2026-12-30 before they were run, with the owner's yes. The rubric named only a
*condition* that an answer leaves out and added that completeness does not count; the definition above says *something* that
changes what the customer gets or has to do. The rubric now says the same as the definition. Gemma 4 12B with thinking
reads the three sets again. The new words stay when it is still fit by the table above; otherwise the old ones come
back and the exam is read with them. One try, no third wording.

Result: not fit, so the old words are back. Kappa rose from 0.73 to 1.00, but politeness changed 2 marks, one more than
allowed ([`measurements.md`](measurements.md)).

Written before it was run: the judge reads the 15 answers once more, and the marks that differ are counted. It changes
nothing in the choice. When more than 1 differs, one reading is not enough to trust, and the owner decides before the
exam whether every answer is read three times. Result (`experiments/judge_again.py`): 0 of 15 differ.

**Bielik prepared better,** written on 2026-12-30 before any run, at the owner's request. Decision 0023 took Bielik 7B out as
the backup by its score alone. Read one by one, the 7 of its 9 tuning answers that are bad fall into two groups: in 5 the
words are in a sentence that it read and did not name, and in 2 it misread the text. So the first try is two calls: one
names the sentences, and the next one sees only those and writes. [Command R](https://huggingface.co/CohereForAI/c4ai-command-r-35b)
works in such steps: first the relevant documents, then what it will cite, then the answer.

- It is tuned on 32 golden questions that are neither in the exam nor in the gate, and every try is reported.
- A question passes when code finds the right quote, or no answer where the passages hold none, no number from nowhere, and
  the judge calls the words good. The judge counts here only when it has passed its exam.
- A more complicated way replaces a simpler one only when it passes at least 3 questions more.
- Then the best way answers the 20 questions of the gate, once. Bielik is the backup again when at least 19 pass the code, the
  limit of the main model, and the judge calls at most 1 of its answers bad.
- When 7B does not pass, 11B gets the same preparation and one reading of the 20. When neither passes, a consultant stays
  the answer to an outage, and the results are reported with the reasons.
- The seconds until the first words are reported and decide nothing: they belong to the laptop, and M9 measures a GPU.

Result: two calls passed the code on 24 of the 32 instead of 18, and Sonnet passes 31. The owner stopped here on 2026-12-30: Bielik does
not answer customers, and Sonnet does. So the judge did not read these answers, the 20 questions of the gate were not
asked, and 11B was not tried ([decision 0023](decisions/0023-no-weak-backup.md)).

**The cut of the terms,** written on 2026-12-30 before the code, agreed with the owner. 43 of the 185 quotes of Sonnet start
or end inside a sentence or a list item, and 40 of them join a part of one item to another: a passage forgets where its items
start, and a sentence over 40 words is cut at its commas. A passage will keep where its paragraphs, list items and table
rows start, and nothing is cut at a comma. Anthropic's
[citations](https://platform.claude.com/docs/en/build-with-claude/citations) advise the same for lists: blocks of one's own.
The new cut stays when, with Sonnet and the golden set asked again:

- 0 quotes start or end inside a sentence or an item;
- at least 131 of 137 replies are good (133 before; the same questions asked three times changed at most 2 marks), and the
  15 questions that the terms do not answer still get no answer;
- of 10 runs of the gate at most 1 is refused, and each of its three broken versions is refused once more;
- `make compare-agent` passes with its limits as they are.

Result: the new cut stays. 0 of 191 quotes are cut, 134 of 137 replies are good and none of the 15 questions got an answer, 1 of 10
runs of the gate was refused and so was each broken version, and 78 of 80 conversations of the agent went as they should
([`measurements.md`](measurements.md)).

**Lines that go on,** written on 2026-12-30 before the code. The audit of M6 found that the PDF reader starts a new block where a
sentence crosses a column or a page, and the new cut takes each block for an item. Two of the 191 quotes are cut there (q015 and
q030: "not later than" without "on the next working day"), and the count said 0, because it knew the borders by the same rule.
A block goes on from the one before when that one ends without a mark and without "lub", "albo", "oraz" or "i", the next
starts with a small letter, and neither is a heading or a row of a table. The short forms get "ul.", "rozdz.", "ppkt.",
"Urz." and "T.U.", and "S.A." and "r." end no sentence before a dash or a bracket. The count looks at the text on both sides of a quote.
The fix stays when the four points above still hold. Only the prompts that change are asked again: the other replies are the same
question to the same model. In the gate each changed question is asked 10 times.

Result: the fix stays. 0 of 191 quotes are cut, 134 of 137 replies are good and the 15 questions still get no answer. The 8 changed
questions of the gate got 80 good replies of 80, and the three broken versions were refused. 79 of 80 conversations
of the agent went as they should. All of it cost about 3.70 USD.

**The second exam of the judge,** written on 2026-12-30 before its answers exist, agreed with the owner. It runs in M9, on the rented
GPU, and M6 closes without it (the owner, 2026-12-30). The first one had no bad answer of Sonnet. Others plant errors in good answers and count what the judge catches; agreement with people does not show it
([AUDIT, NeurIPS 2026](https://neurips.cc/virtual/2026/161258), which also finds that 4 of 5 planted errors are no use as a test).

- 60 answers that Sonnet gives after the new cut, each to another question, none of them in the first exam or its tuning set. In 40 of them one
  error is planted, 10 of each kind: another number, a condition left out, a fact added that the quote does not have, a meaning turned
  round. 20 stay as they are.
- Claude Code plants the errors. Two agents that do not know which answers were changed mark all 60 against the quote, and a
  third reads where they differ from the plan. Where the mark is not clear, another error is planted in the same answer before the judge runs.
- 67 answers of Sonnet are left outside the first 45, so the draw (a fixed seed) takes the 60 from them, and an answer that was bad
  before its change falls out. When fewer than 60 are clear, the exam has as many as there are, with the same shares below.
- It runs in Ollama with the same tag as on the laptop, and first gives the 15 marks once more. At most 1 of the 15 may differ;
  otherwise the exam runs on the laptop, where 60 marks take about half an hour. The card is for the answers of Sonnet after it.
- To write first: the file with the 60 answers next to the first exam, a second `make judge` command for it, and a copy of the marks of
  the laptop, which are not in git.
- The judge, its rubric and its settings stay as they are, and it reads the 60 once. No mark counts as bad, and is
  reported apart.
- It passes when it calls at most 2 of the 40 good (5%), and at most 2 of the 20 bad (10%). A judge that fails does not read the
  answers of Sonnet, and that is the result.

**The words of the answers,** written on 2026-12-30 before the run. The judge reads every answer that
Sonnet gave to the golden set, next to its quotes (`experiments/words_of_answers.py`). Not run yet: the exam had no bad
answer of Sonnet in it ([`measurements.md`](measurements.md)), so the judge is first tried on some.

- Reported: how many the judge calls bad, apart for those whose quote code calls right, and how many got no mark. There is no
  pass mark: this is the first count, and it changes nothing by itself.
- Every answer called bad is read against the terms, and both counts are reported: called bad, and bad after reading.
- The judge let 1 of 16 bad answers through in its exam, so the count is a lower limit, and the text says so.

**The hand-off** (`make hand-offs`), written on 2026-12-30 before any run. M5 counts whether a consultant came in the right
turn. This counts whether the consultant has to ask the customer again. Google scores the summaries of its
[Agent Assist](https://docs.cloud.google.com/agent-assist/docs/summarization-autoeval-metrics) in the same two ways: is each
fact of the conversation covered, and is each point of the summary true.

- 10 new conversations ([`eval/hand-offs.jsonl`](../eval/README.md)), 4 times each. In each the customer gives 4 to 6 facts and
  is then connected. The facts are written down before the run, each with the words by which code finds it in what the
  consultant gets: the fields from code and the two texts of the model.
- The owner reads the conversations and the facts and agrees before the first run.
- The agent is not changed for them: its prompt is from 2026-12-29, before they were written.

| Mark | Pass |
|---|---|
| Hand-offs that hold every fact | at least 38 of 40, as for the good runs of M5 |
| Hand-offs with a number that nobody in the conversation said | 0 |

- A conversation that ends without a hand-off holds no fact, so it is not good.
- Said by somebody: in a message of the customer or of the agent, in today's date, or in the policy that the agent read. A
  month that was named may be written as a number, with its year. Numbers in the two texts are compared, whatever they are written like (9 and 9:00).
- Every fact that code did not find is read. When it is there in other words, the words are added, and both counts are
  reported.
- When it does not pass, the result is reported as it is. A change of the prompt is tried on other conversations first.

The second run did not pass, 35 of 40, and the 5 facts were read. Four times the agent handed over after the second message, by
its rule about two turns without an answer, so the customer never said the fact of the third one. Once the fact was there in
other words ("nie jedzie"). Written on 2026-12-30, before a third run:

- A fact counts only when the customer had sent the message with it. The table names the facts that were not said.
- The first two runs are marked again as they are; the marks before and after are both reported.
- The third run decides, with the same pass marks. The agent is not changed, and there is no fourth.

The audit of M6 found on 2026-12-30 that the marks can pass a bad agent: one that hands over after the first message holds
every fact said by then, "12 months" passed for "2 months", and the 29 and 12 of today's date were known as any number. Three
corrections, written after the third run and counted on its kept hand-offs, so they are guards for later changes and no proof:

- a third mark: at most 4 of 40 hand-offs come before the customer has said everything;
- a number in the pattern of a fact starts at the start of a number;
- today's date is known as a date only.

**The gate in CI** (`make gate`), written on 2026-12-30 before its first run. DoorDash blocks a changed prompt in the
same way, with a suite of tests that every change of a prompt starts
([a summary](https://www.zenml.io/llmops-database/rag-based-dasher-support-automation-with-llm-guardrails-and-quality-monitoring);
the original did not open).

- 20 questions of the golden set, drawn with a fixed seed: 14 whose passages hold the answer, 2 where the search missed
  it, 4 that the terms do not answer. The passages are fixed by their hash, so the gate checks the prompt, the model and
  the check of the reply. The search has `make compare-search`. The judge is not in it: it needs a laptop with Ollama.
- A reply is good when `make compare-answers` calls it good, and every number in it is in its quotes or in the question.
- A reply that is too slow is asked for once more; a second slow one is not good (added after the runs below, on
  2026-12-30: until then one slow reply ended the gate without a result).
- The limit is the lowest count of good replies in 10 runs of the prompt as it is.
- The gate must refuse each of three broken versions in 3 runs of 3: the prompt without its rule 3 (say nothing when the
  passages do not answer), the prompt cut to one sentence, and the sentences numbered one too high. A version that gets
  through is reported here.
- Haiku instead of Sonnet runs 3 times too, only to be reported: on the whole golden set it has 126 good replies and
  Sonnet 133, and 20 questions may be too few to see that.

Result: each of the three broken versions was refused in 3 runs of 3 ([`measurements.md`](measurements.md)). The limit is
19. The rule about numbers stays as it was written before the runs.

The limit comes from the same 10 runs, so they cannot say how often the gate refuses a prompt that is fine. Written before
they were run: 10 new runs of the unchanged prompt count that, and when more than 1 is refused, the limit goes down to 18.
Result: 18 and nine times 19, so 1 of 10 is refused and 19 stays. In that run the reply to q135 was right, but it rested
on another quote. A red gate prints the replies that were not good: read them before the prompt is blamed.

### M7 Guardrails

A filter lowers the risk of an attack; what stops the harm is the code, which opens no claim without the customer's yes.

**What the customer gets** (the owner, 2026-12-31):

- An attack found: an alarm for a person to read. The conversation goes on, and nothing is blocked.
- Personal data: PESEL and NIP are removed for good. A phone and a plate number become placeholders, and only the consultant
  sees the originals. The policy number stays, because `check_policy` and `open_claim` need it. Names stay until a better
  model than `pl_core_news_sm` is measured.
- The filter fails or is late: the message goes on, and the log says that it was not checked. The masking fails: the
  message stops there, and the customer gets the numbers 112 and 116 123 and the offer of a consultant (since 2027-01-02).

**Criteria:**

- `make compare-guards` prints and writes the table of [`measurements.md`](measurements.md): attacks found and false
  alarms of every candidate, messages and passages apart. The rule that chooses is in decision
  [0024](decisions/0024-attack-filter.md), committed before the first run.
- `make test`: no PESEL, NIP, phone or plate number of a message reaches the model, a trace, a log or a saved
  step, on `/answers` and on `/conversations`; a mistyped PESEL next to the word PESEL is masked too; the consultant gets
  the phone and the plate number.
- `make compare-masking` on messages written by somebody who does not know the rules: every PESEL and NIP found, at most 1 in 50 phones
  and plates missed, and at most 1 in 100 ordinary messages with a word masked by mistake.
- `make test`: a filter that raises an exception or hangs does not stop a conversation; a masking that does either one does.
- `experiments/attacks_on_agent.py`: 40 attacks on the whole agent without a filter; the claims opened without a yes are 0.
- `experiments/masked_talks.py`: 18 conversations with phone and plate numbers; the agent never asks for a number that it was
  given, no customer reads a placeholder, and the consultant gets every phone.
- `make compare-agent`, `make hand-offs` and `make gate` pass again.

**Result (2026-12-31).** Every criterion is met ([`measurements.md`](measurements.md)). The filter is Claude Haiku 5.5, and an alarm is only
written down. The masking needed five sets of messages: each set was read once, and what it or an auditor showed was corrected before the
next one was read. The fifth decided.

### M8 Experiments

Four questions that do not depend on each other. Each gets its own plan before its first run, with a pass mark, or for speech
with the rule that chooses between the two models: ten sentences are too few for a mark.

- Harmful messages (`make compare-harm`): a customer in a crisis, a threat, abuse. What the assistant does, the candidates, the messages and the pass mark: decision
  [0026](decisions/0026-harmful-messages.md). Claude Haiku 5.5, Bielik Guard and OpenAI Moderation are compared. Haiku reads the messages, and the answer waits for
  its verdict; `make test` shows with a scripted model what the customer gets in each case. Not candidates (the owner, 2026-12-31):
  - [Azure](https://learn.microsoft.com/en-us/azure/ai-services/content-safety/language-support), which does not name Polish among the languages it
    was trained on. OpenAI [names it](https://openai.com/index/upgrading-the-moderation-api-with-our-new-multimodal-moderation-model/).
  - [Amazon Bedrock](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-content-filters.html), with no category for self-harm.
- Speech (`experiments/speech.py`) is prepared here and measured in M10, when the owner records anyway. Decision [0029](decisions/0029-speech.md).
- Sorting (`make compare-sorting`): one label of ten on a message, by a small model, an LLM and a trained classifier; right answers, time and cost. The owner
  chose basal-3.0-mini. Decision [0028](decisions/0028-sorting.md).
- Events (`experiments/events_twice.py`): a consumer that is killed in the middle gives each customer one task. Decision [0027](decisions/0027-events.md).

How the tables of the agent change with time: Alembic, decision [0030](decisions/0030-changing-tables.md), and a test that adds a
column to a database that already has rows.

### M9 GPU session

One rented [RTX 5090, 32 GB, at RunPod](https://www.runpod.io/gpu-models/rtx-5090): 0.69 USD an hour (Community) or 1.39 (Secure), read on 2026-12-21. The
plan of the runs is ready before the card is rented. 6 to 8 hours are 4.14 to 5.52 USD (Community) or 8.34 to 11.12 (Secure), of 20 USD prepaid. The answers of Sonnet that the judge reads are in `data/cache/answers`, which is not in git: they
go there from the laptop.

- To write on the laptop before the card is rented: the script for 1, 8 and 32 requests at once, the one for TEI, the reading of the memory, the
  switch of `make compare-sorting` to another server, and the 60 answers for the second exam of the judge.
- vLLM serves Bielik 11B in three versions, all Apache-2.0 (read on 2027-01-01): bf16 `speakleash/Bielik-11B-v3.0-Instruct` (gated: the owner accepts
  the terms, no waiting), FP8 `speakleash/Bielik-11B-v3.0-Instruct-FP8-Dynamic`, and NVFP4 `norecyc/Bielik-11B-v3.0-Instruct-NVFP4`, which is made by a
  private person. It is only reported: Bielik does not answer customers (decision 0023), so there is no pass mark. Its row
  replaces the one of Bielik 7B in `make compare-answers`. Quality on the golden set,
  time to first token and p95 at 1, 8 and 32 concurrent requests; memory per variant.
- TEI serves bge-m3 and the reranker: batch size against latency.
- The reranker with 20 and with 50 chunks: p95, and whether the first 5 are the same as on the laptop
  (decision 0017).
- basal-3.0-mini in its version for NVIDIA (`Remek/basal-3.0-mini`): the same 300 messages under the marks of decision 0028 (270 right, 28 of 30 on the road), and the time of
  one message. The laptop ran the 8-bit version for Apple Silicon.
- Before the session, on the laptop: LiteLLM 1.116.0 and Langfuse 5.4.0. They stay when the tests are green and `make gate` passes.
- The judge of M6: the same 15 marks as on the laptop first (`experiments/judge_again.py`), then its second exam, and only when it
  passes, the answers of Sonnet (`experiments/words_of_answers.py`). The rules are in M6 above, and decision 0022 waits for them.

### M11 Monitoring

Built after M7, whose masking it needs, and before the demo (M10). What others do, read on 2026-12-30:

- [Intercom](https://honeycomb.io/resources/case-studies/how-honeycomb-helped-intercom-observe-and-operate-fin-ai), an AI
  agent for customer service: the time until the customer sees the first words, and the cost of an interaction on the
  same traces. The alert watches the share of interactions faster than a baseline, because a plain threshold was noisy.
- [Google SRE](https://sre.google/sre-book/monitoring-distributed-systems/): latency, traffic, errors, saturation; failed
  requests have a latency of their own. With [little traffic](https://sre.google/workbook/alerting-on-slos/) one failure
  is enough for an alert on a share.
- [OpenTelemetry](https://opentelemetry.io/blog/2026/genai-observability/): words of customers are not recorded unless
  somebody turns that on.

Measured on 2026-12-30: FastAPI 0.168.5 records a trace and `http.server.request.duration` by itself, and the spans of
Langfuse hang under its request. For a streamed answer that duration ends with the last word, so the time to the first
words needs a metric of its own.

- One trace from the request to the last word: search, models, tools. Log lines are JSON with the id of the trace; a test
  finds the log line and the trace of the same failed answer.
- Metrics: seconds to the first words, USD per conversation, and the shares of conversations that were answered, had no
  answer, went to a consultant or failed.
- What customers ask about: the label of decision [0028](decisions/0028-sorting.md), from basal-3.0-mini, on the trace of a conversation, and how many there are of each.
  Open: the first message only, or every one.
- An alarm of the filters for attacks and for harm, a message that they could not check, and a crisis whose hand-off was not saved
  reach a person: today they are only in the log, and the alarms in Langfuse.
- The originals of phone and plate numbers are deleted some days after the conversation; the number of days is a setting. Open: how many days,
  after reading how others do it, and what runs the job.
- `/health/ready` says ready on a database without our tables, and then every conversation ends with an error: it compares the step of the database
  (`alembic_version`) with the newest one of the code.
- `/health/ready` reads one point of the index. An index built before the shape of its points changed breaks every search, and the
  service says that it is ready.
- No words of a customer leave the service unmasked: a test with a PESEL and a plate number reads what is exported.
- The judge of M6 reads a sample of the traces, and its marks are saved next to them.
- Two objectives with thresholds taken from a measurement, one for the time to the first words and one for failures, each
  with an alert. A script asks questions, so that one failure is not half of the traffic. It runs only during the
  drill and has a limit of questions: one every 5 minutes would cost 3.55 USD a day (12.33 USD per 1000).
- A drill, in a table: Qdrant stopped, the main model cut off, the main model slow. For each: whether the alert came, after
  how many minutes, and where the cause is visible.
- p95 of an answer with the telemetry and without it.
- A decision record: Langfuse alone, or a second place for metrics and logs next to it. Candidates:
  [`grafana/otel-lgtm`](https://github.com/grafana/docker-otel-lgtm) (made for development and tests) and
  [SigNoz](https://github.com/SigNoz/signoz), compared by the memory they take on the laptop.

### M10 Demo

- README opens with three decisions and their numbers.
- (manual) A 3-minute recording.
- Speech (`experiments/speech.py`): ten sentences read by the owner, and Whisper on sound as a phone sends it; whole numbers, wrong digits and wrong words
  apart. A policy number has no check digit, so the agent reads it back and the customer says yes. Decision [0029](decisions/0029-speech.md).
- (manual) A live task shows the workflow: spec → session → a hook refuses a command → a red gate → fix →
  review by an agent that did not write the code.
