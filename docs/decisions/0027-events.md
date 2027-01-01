# 0027 Events: Kafka, and the mark "already done" in the same transaction as the effect

## Status

Accepted (2026-12-31). The decision and the pass mark were written before the experiment ran; the evidence was added after it.

## Context

When a conversation is handed off, somebody has to get a task. An event decouples the two: the service says that it happened, and another
program makes the task. That program can die at any moment. Kafka then gives the message to the next one again, because its place in the topic
was not saved, so the same customer could get two tasks.

How others do it, read on 2026-12-31:

- [Conduktor](https://www.conduktor.io/blog/building-idempotent-consumers.md) writes the key of the message in the same transaction as the
  effect for a consumer with a relational database. It keeps Redis `SET NX` for effects that may repeat: a crash between Redis and the database
  loses the message or does it twice.
- [Segment](https://segment.com/blog/exactly-once-delivery/) removes duplicates among hundreds of billions of messages with a small
  database on the disk of each worker, and left a large Memcached for it.

The parts, read on the same day:

| Part | Choice | Other ones |
|---|---|---|
| Broker | [Apache Kafka](https://github.com/apache/kafka) 4.4.0, the official image, 34 597 stars, Apache-2.0 | Redpanda speaks the same protocol; its repository was marked as archived |
| Client | [confluent-kafka](https://github.com/confluentinc/confluent-kafka-python) 2.16.2, 46.5 million downloads a month, from the company behind Kafka; its asyncio classes are no longer experimental since 2.13.0 | [aiokafka](https://github.com/aio-libs/aiokafka): 15.6 million, 1407 stars, written for asyncio |

## Decision

A consumer inserts the key of the message and the effect in one transaction of Postgres, and saves its place in the topic afterwards. The key
is made by the sender (the id of the conversation), so a message that was sent twice has the same one.

## What the experiment has to show

`experiments/events_twice.py`, on a real broker, Postgres and Redis. Ten customers ask for a consultant. A separate process reads the messages
and dies (`SIGKILL`) at the fifth one, and a second process of the same group goes on. Five ways of saving, each in three cases: killed after its
first step, killed after its second step, and not killed but with the fifth message sent twice by the sender.

Passes when the chosen way gives exactly one task to each of the ten customers in all three cases, and its fifth customer was really delivered twice
in all three. The other ways are the check of the counter: it has to show at least one lost and at least one doubled task among them.

## Evidence

One run of `experiments/events_twice.py` on 2026-12-31, 19 seconds, on the laptop of the owner. Tasks of the fifth customer; one is right. In brackets: how many times its message was
delivered.

| How the consumer saves | killed after its first step | killed after its second step | sent twice |
|---|---|---|---|
| the place, then the task | 0 (1) | 1 (1) | 2 (2) |
| the task, then the place | 2 (2) | 1 (1) | 2 (2) |
| a mark in Redis, then the task | 0 (2) | 1 (2) | 1 (2) |
| the task, then a mark in Redis | 2 (2) | 1 (2) | 1 (2) |
| **the mark and the task in one transaction** | 1 (2) | 1 (2) | 1 (2) |

The chosen way passes, and the counter sees both a lost task and a doubled one in the others. The other nine customers got one task each
in the chosen way.

## Alternatives

- **Save the place first:** a crash loses the message.
- **Effect first, no mark:** a crash doubles the effect.
- **`SET NX` with a TTL in Redis:** the mark and the effect are two writes in two systems.
- **Exactly-once transactions of Kafka:** they cover what is read from and written to Kafka, not a table in Postgres.

## Consequences

- The table of marks grows by one row for each message and has to be cleaned, after longer than any message can come back.
- One transaction does not cover an SMS or an e-mail: those need a key that the other side checks.
- Not covered here: the sender. The service saves the hand-off and sends the event in two steps, so a crash between them loses the event.
  The usual answer is a table of events saved in the same transaction (outbox); it is needed on the day the service sends events.
