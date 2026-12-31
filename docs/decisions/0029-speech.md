# 0029 Speech in Polish over the phone: what a transcript does to a number

## Status

Proposed (2026-12-31), written before any recording exists.

## Context

On the phone the assistant gets a transcript instead of text. One wrong digit of a policy number opens the policy of nobody, or of somebody else.

What others measured, read on 2026-12-31:

- [939 Polish phrases from reports of ultrasound and head-and-neck scans](https://github.com/kocasp/radiology_asr_research): Whisper large-v3 has 8.0% of wrong
  words and large-v3-turbo 9.8%, both 2.8% of wrong numbers, the lowest of the open models. The paid `gpt-4o-transcribe` has 6.0% and 1.9%.
- [PUMA](https://arxiv.org/pdf/2608.21853), table 2, right words: large-v3 86.4%, turbo 85.7%, `gpt-4o-transcribe` 86.5%, ElevenLabs Scribe v2 93.2%.
- We found no result for Polish at 8 kHz, which is what a phone call has.

The parts: [Whisper](https://github.com/openai/whisper) large-v3 and large-v3-turbo (MIT) through
[mlx-whisper](https://pypistats.org/packages/mlx-whisper), 656 thousand downloads a month. [faster-whisper](https://pypistats.org/packages/faster-whisper) has 25.4 million, and it is what a server with
an NVIDIA card would run, but on a Mac it uses only the processor: [21 s against 4 s](https://qiita.com/Satoshi_Numasawa/items/37e01a9ce8ba021c0192) for the same half a minute of speech.
[jiwer](https://pypistats.org/packages/jiwer) counts wrong words, 3.6 million downloads a month.

## Decision

Nothing in the service. An experiment, `experiments/speech.py`, answers how often a number survives, and which of the two models we would take.

**The recording.** Ten sentences of [`eval/speech.jsonl`](../../eval/speech.jsonl), read by the owner as they would be said on the phone. Every number is invented: each
PESEL has a right check digit and a date of birth in the future, each plate has a letter that
[Polish plates do not use](https://api.sejm.gov.pl/eli/acts/DU/2024/1709/text.html) after the letters of the region (B, D, I, O, Z; § 31). The recording stays in `data/`, outside git.

**The sound.** Each sentence twice: as recorded, and as a phone sends it (8 kHz, G.711 A-law). Each with and without a hint for the model, a sentence with the shape of
the numbers and none of the ten values.

**What is counted.**

- Numbers that are whole: all digits and letters right, in order, with no other digit or letter next to them. Spaces, marks and the names of letters ("PEEL",
  "zet") do not matter; a number written in words is not whole, because nothing in the service reads it. This one decides.
- Wrong digits, of all digits: replaced, lost and added. A whole number has none. With a wrong one, other digits
  of the transcript count too: "the 2nd instalment" is one mistake more.
- Wrong words (WER), without a whole number and without words that have a digit, because "82" and "eighty two" are the same thing to a customer. A
  number written in words, or its letters heard wrong, stays in the text and raises it.
- Seconds for one sentence, on the laptop of the owner.

**Which model:** the one with more whole numbers in the phone version without the hint, and turbo on a tie, because it is faster.

**What ten sentences cannot show:** that a number may be used without asking. Even 10 of 10 allows 1 wrong number in 4 (95%). So the agent reads a number back and
the customer says yes, whatever the result.

## Alternatives

- **A paid service:** `gpt-4o-transcribe` has fewer wrong words and numbers in the first table and the same in the second. Scribe v2 is far ahead in the
  second, but it writes numbers in words, and the first table counts 97.7% of them as wrong. The recording would leave the laptop. The next ones to
  measure when speech becomes a part of the service.
- **A synthetic voice instead of a person:** it reads every digit clearly, so it would flatter the models. It only checks that the script works.
- **The keypad of the phone for numbers:** the usual way of a call centre, exact, and it needs a telephone line. Worth keeping next to speech.

## Consequences

- One voice, one microphone, no noise of a street: the result is an example, not a rate for customers.
