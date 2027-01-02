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
its name next to it. Elsewhere the check digit decides, so that an order number of eleven digits stays. Spaces and dashes of a web page
or a PDF count as the common ones. A plate begins with one of the 689 codes of the regulation
([Dz.U. 2024 poz. 1709](https://api.sejm.gov.pl/eli/acts/DU/2024/1709/text.html), with its changes of 2025 and 2026). VINs, bank
accounts and numbers in the shape of our policies and claims (PL-123456, SZK-1) are never masked; a policy number of another
insurer can be.

**Where.** At the entrance of `Agent.turn` and of `/answers`, before the model, the trace, the log and the saved step. The
customer reads their own numbers: the placeholders in a reply are changed back on the way out, also when one is cut
between two pieces of the stream. `/answers` keeps nothing.

**The originals** are in a table of their own in our Postgres: conversation, placeholder, value. The conversation, the claim and the
hand-off hold only placeholders, and the view `for_consultant` joins them. The originals of a conversation can be deleted
without touching the rest; no job deletes them yet.

**When it fails,** nobody reads the message, the filter for harm included, so the customer gets the numbers 112 and 116 123 and the offer of a
consultant ([0026](0026-harmful-messages.md), "A message that could not be masked"; its limit is a Postgres that is down). It fails after 1 second of searching, after 2 with the
wait for a free thread, and in a conversation after 5 with the table of the originals. In a conversation the second failure in a
row connects the consultant; `/answers` has no memory, so it offers one each time.

**Presidio** ([`presidio-analyzer`](https://github.com/microsoft/presidio) 2.2.366, MIT, 13k stars, 7.4M downloads a month, last commit on
the day of this decision) gives the check of a PESEL, the phone rule on top of Google's `phonenumbers`, and the frame for our
own rules: NIP, Polish plates, mistyped numbers. Its rules run without a language model, one by one.

## Alternatives

- **The originals encrypted, with the key outside the database.** Better when somebody gets a copy of the database, and what a
  company should do. Here it adds a key to keep and to rotate, for invented customers.
- **No originals at all.** Then the consultant asks for the phone number again.
- **Our own patterns without Presidio.** Fewer packages, and most of our patterns are our own anyway. Presidio stays for its
  two rules and because a model for names can be put into the same frame later.
- **Names with `pl_core_news_sm`.** In 199 ordinary messages it found 10 persons, all of them wrong (counted once, no script). Names wait for a better model.

## Consequences

- Four new packages: `presidio-analyzer`, `phonenumbers`, `tldextract`, `requests-file`. Presidio wants NumPy below 2.5 and `preshed` below
  3.0.14, so NumPy went from 2.5.5 to 2.4.6 and `preshed` from 3.0.16 to 3.0.13. It also installs spaCy with the service, without any language model; until now
  spaCy came only with the group `lemmas`.
- Presidio skips a pattern that takes too long and only logs it. That would let data through, so `find` raises an error
  when the time is over.
- `make compare-masking` counts what gets through, on messages by writers who did not know the rules
  ([`measurements.md`](../measurements.md)). The fifth set decided, 200 messages that the rules read once: no PESEL of 60 and no NIP of 25
  got through, 2 of 100 phones and plates did (limit 2), and 1 of 100 ordinary messages has a word masked by mistake (limit 1).
  Two of the four marks are at their limit.
- What an example shows once, a random draw shows as a class: 7 policy numbers in 1000 were masked as phones, and no set of
  messages had shown it. The draws are unit tests now, with the signs of a web page between the digits.
- **Known mistakes,** each with a unit test. Masked, though nobody's: a motorcycle (CB500F, R1250GS), a code START20, an invoice AB29172, a
  number of twelve digits in groups of three. The agent reads a placeholder there; the customer and the consultant read the word
  itself. Not masked: a motorcycle plate of the old kind (TK 8981), a Dutch plate (XT-482-N, only a part is masked), a plate broken at the end of a line, a
  plate in lower case with a space after letters that are a word too ("wy 13424"), a plate that
  begins with WZ and has no word such as "auto" before it (WZ is also a delivery note), and a PESEL with the letter O for a zero. A PESEL with
  two digits missing is mostly taken for a phone and kept (2580 of 3000 random ones); otherwise it stays in the text.
- **By chance:** 8 in 100 random numbers of ten digits are masked as a NIP, and 4 in 1000 of eleven digits as a PESEL, which needs a birthday too.
  Numbers with nothing but a space between them can still be cut in the wrong place; a unit test draws 600 such mixes.
- A NIP begins with 1 to 9 and has no 00 after that: the pattern `TNrNIP` in the
  [schemas of the ministry of finance](http://crd.gov.pl/xml/schematy/dziedzinowe/mf/2022/01/05/eD/DefinicjeTypy/ElementarneTypyDanych_v10-0E.xsd).
- The claim keeps a placeholder too, so a program that reads claims has to join `originals`, as `for_consultant` does for hand-offs.
- A name with an address stays in the text. Nothing here makes a conversation anonymous.
