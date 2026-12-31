# 0025 Personal data is masked before anything reads a message, with Presidio

## Status

Accepted (2026-12-31). The owner decided what is removed, what is kept for the consultant and where it is kept.

## Context

Customers write their PESEL, NIP, phone and plate number in the chat. Without a mask they go to the provider of the model, to
Langfuse, to the logs and to the saved steps of LangGraph. The agent needs none of them: it finds a policy by its number.
The consultant who takes over needs the phone and the plate.

How others do it, read on 2026-12-31:

- [Amazon Connect](https://docs.aws.amazon.com/connect/latest/adminguide/example-contact-lens-output-locations.html) keeps the
  redacted conversation and the original one in separate places.
- [Salesforce](https://developer.salesforce.com/docs/einstein/genai/guide/data-masking.html) sends placeholders such as
  `<Person_0>` to the model and puts the data back into the reply.
- The [EDPB](https://edpb.europa.eu/system/files/2025-02/edpb_summary_202501_pseudonymisation_en.pdf) names two ways to come back to
  the original: a table of pairs or a secret key, both kept apart from the data.

## Decision

**What is masked** (the owner):

| Data | In the text | Original |
|---|---|---|
| PESEL, NIP | `[PESEL]`, `[NIP]` | nowhere |
| Phone, plate number | `[TELEFON_1]`, `[AUTO_1]`: the same number keeps its placeholder in the whole conversation | table `originals` |
| Policy number, names, addresses | as written | - |

A mistyped PESEL or NIP is somebody's data too. With the word PESEL anywhere in the message, each eleven digits count as one; a NIP needs
its name next to it. Elsewhere the check digit decides, so that an order number of eleven digits stays. Policy and claim
numbers, VINs and bank accounts are never masked.

**Where.** At the entrance of `Agent.turn` and of `/answers`, before the model, the trace, the log and the saved step. The
customer reads their own numbers: the placeholders in a reply are changed back on the way out, also when one is cut
between two pieces of the stream. `/answers` keeps nothing.

**The originals** are in a table of their own in our Postgres: conversation, placeholder, value. The conversation, the claim and the
hand-off hold only placeholders, and the view `for_consultant` joins them. The originals of a conversation can be deleted
without touching the rest; no job deletes them yet.

**When it fails** or takes over 5 seconds, nobody reads the message: the customer is offered a consultant, and connected after a
second failure in a row.

**Presidio** ([`presidio-analyzer`](https://github.com/microsoft/presidio) 2.2.366, MIT, 13k stars, 7.4M downloads a month, last commit on
the day of this decision) gives the check of a PESEL, the phone rule on top of Google's `phonenumbers`, and the frame for our
own rules: NIP, Polish plates, mistyped numbers. Its rules run without a language model, one by one.

## Alternatives

- **The originals encrypted, with the key outside the database.** Better when somebody gets a copy of the database, and what a
  company should do. Here it adds a key to keep and to rotate, for invented customers.
- **No originals at all.** Then the consultant asks for the phone number again.
- **Our own patterns without Presidio.** Fewer packages, and most of our patterns are our own anyway. Presidio stays for its
  two rules and because a model for names can be put into the same frame later.
- **Names with `pl_core_news_sm`.** In 199 ordinary messages it found 10 persons, all of them wrong. Names wait for a better model.

## Consequences

- Four new packages: `presidio-analyzer`, `phonenumbers`, `tldextract`, `requests-file`. Presidio wants NumPy below 2.5 and `preshed` below
  3.0.14, so both went back one version.
- Presidio skips a pattern that takes too long and only logs it. That would let data through, so `find` raises an error
  when the time is over.
- `make compare-masking` counts what gets through, on messages by writers who did not know the rules
  ([`measurements.md`](../measurements.md)). The rules were corrected on 650 messages, 500 of them in the repo, and then read 200 new
  ones once. Three limits of four are met: no PESEL of 60 and no NIP of 25 got through, and 2 of 102 phones and plates did (limit 2).
- **The fourth limit is not met:** 3 of 100 ordinary messages have a word masked by mistake, and the limit is 1. All three
  words have the shape of a plate: a motorcycle (cb500f), a discount code (ZIMA15) and a parcel locker (WAW204M). The agent reads
  `[AUTO_1]` there; the customer and the consultant read the word itself.
- What an example shows once, a random draw shows as a class: 3000 random numbers of each kind showed that 7 policy numbers in 1000
  were masked as phones. The draw is a test now.
- The claim keeps a placeholder too, so a program that reads claims has to join `originals`, as `for_consultant` does for hand-offs.
- A name with an address stays in the text. Nothing here makes a conversation anonymous.
