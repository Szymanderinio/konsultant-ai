"""How often does a number survive speech recognition over the phone (decision 0029)?

    uv run --with mlx-whisper==0.4.3 --with jiwer==4.0.0 python -m experiments.speech record
    uv run --with mlx-whisper==0.4.3 --with jiwer==4.0.0 python -m experiments.speech

`record` shows the ten sentences one by one and records each with ffmpeg; Enter starts and ends it.
The recordings stay in `data/speech/`, which git ignores.
"""

import importlib
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from time import perf_counter
from typing import Protocol, cast

from pydantic import BaseModel

from konsultant_ai.corpus.build import ROOT
from konsultant_ai.evaluation.compare_guards import load

SENTENCES = ROOT / "eval" / "speech.jsonl"
RECORDINGS = ROOT / "data" / "speech"
FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
MICROPHONE = ("-f", "avfoundation", "-i", ":default")
MODELS = {
    "large-v3": ("mlx-community/whisper-large-v3-mlx", "49e6aa28"),
    "large-v3-turbo": ("mlx-community/whisper-large-v3-turbo", "a4aaeec0"),
}
# The shape of the numbers, and none of the ten that are read.
HINT = "Mój PESEL to 44051401359, polisa PL-123456, szkoda SZ-12345, auto WX 12345."
SOUNDS = ("as recorded", "phone")


class Sentence(BaseModel):
    id: str
    kind: str
    number: str
    text: str


class _Hub(Protocol):
    def snapshot_download(self, name: str, *, revision: str) -> str: ...


class _Whisper(Protocol):
    def transcribe(self, audio: str, **how: object) -> dict[str, object]: ...


class _Jiwer(Protocol):
    def wer(self, reference: list[str], hypothesis: list[str]) -> float: ...


@dataclass(frozen=True, slots=True)
class Heard:
    whole: bool
    wrong_digits: int
    digits: int


# How a letter of the ten numbers is read out, when the model writes its name instead of it.
NAMES = {
    "A": "a", "B": "be", "D": "de", "G": "gie|ge", "I": "i", "K": "ka", "L": "el", "P": "pe",
    "R": "er", "S": "es", "W": "wu", "Z": "zet",
}  # fmt: skip


def shape(number: str) -> re.Pattern[str]:
    """The number with any marks and spaces inside. No letter or digit may touch it, and between it
    and another digit there must be a word: 11 digits inside 12 are another number."""
    each = [f"(?:{one}|{NAMES[one]})" if one in NAMES else one for one in number]
    return re.compile(
        rf"(?<![^\W_])(?<!\d[\W_])(?<!\d[\W_]{{2}}){r'[\W_]*'.join(each)}(?![^\W_])(?![\W_]*\d)",
        re.IGNORECASE,
    )


def words(text: str, number: str) -> str:
    """The words apart from the number and from every word with a digit in it."""
    rest = shape(number).sub(" ", text)
    kept = [
        re.sub(r"[\W_]", "", word).lower()
        for word in re.split(r"[\s.-]+", rest)
        if not re.search(r"\d", word)
    ]
    letters = re.sub(r"\d.*", "", number).lower()  # what is left of a number heard wrong
    return " ".join(word for word in kept if word and word != letters)


def distance(a: str, b: str) -> int:
    """Replaced, lost and added characters (Levenshtein)."""
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        row, before = [i], row
        for j, y in enumerate(b, start=1):
            row.append(min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (x != y)))
    return row[-1]


def heard(sentence: Sentence, transcript: str) -> Heard:
    """When the number is whole, other digits ("the 2nd instalment") are no mistake."""
    right = re.sub(r"\D", "", sentence.number)
    if shape(sentence.number).search(transcript):
        return Heard(whole=True, wrong_digits=0, digits=len(right))
    return Heard(False, distance(right, re.sub(r"\D", "", transcript)), len(right))


def run(*command: str) -> None:
    _ = subprocess.run([FFMPEG, "-y", "-loglevel", "error", *command], check=True)  # noqa: S603


def as_sent_by_a_phone(recording: Path, out: Path) -> None:
    """8 kHz and G.711 A-law, then back to the 16 kHz that Whisper reads."""
    call = out.with_suffix(".alaw.wav")
    run("-i", str(recording), "-ac", "1", "-ar", "8000", "-c:a", "pcm_alaw", str(call))
    run("-i", str(call), "-ar", "16000", "-c:a", "pcm_s16le", str(out))


def record(sentences: Sequence[Sentence]) -> None:
    RECORDINGS.mkdir(parents=True, exist_ok=True)
    for sentence in sentences:
        _ = input(f"\n{sentence.id}: {sentence.text}\nEnter starts the recording. ")
        out = RECORDINGS / f"{sentence.id}.wav"
        command = [FFMPEG, "-y", "-loglevel", "error", *MICROPHONE, "-ac", "1", str(out)]
        with subprocess.Popen(command, stdin=subprocess.PIPE) as process:  # noqa: S603
            _ = input("Read it now. Enter ends the recording. ")
            _ = process.communicate(b"q")
        if process.returncode or not out.exists():
            raise SystemExit("nothing was recorded: allow the terminal to use the microphone")


def transcripts(files: Sequence[Path], model: str, hint: str | None) -> list[tuple[str, float]]:
    whisper = cast(_Whisper, cast(object, importlib.import_module("mlx_whisper")))
    name, revision = MODELS[model]
    hub = cast(_Hub, cast(object, importlib.import_module("huggingface_hub")))
    path = hub.snapshot_download(name, revision=revision)
    said: list[tuple[str, float]] = []
    for file in [files[0], *files]:  # the first one loads the model and is not counted
        start = perf_counter()
        reply = whisper.transcribe(
            str(file), path_or_hf_repo=path, language="pl", temperature=0.0, initial_prompt=hint,
        )  # fmt: skip
        said.append((str(reply["text"]), perf_counter() - start))
    return said[1:]


def row(
    name: Sequence[str],
    sentences: Sequence[Sentence],
    said: Sequence[tuple[str, float]],
    jiwer: _Jiwer,
) -> str:
    counted = [heard(s, text) for s, (text, _) in zip(sentences, said, strict=True)]
    pairs = [
        (words(s.text, s.number), words(text, s.number))
        for s, (text, _) in zip(sentences, said, strict=True)
    ]
    wer = jiwer.wer([right for right, _ in pairs], [got for _, got in pairs])
    cells = [
        *name,
        f"{sum(one.whole for one in counted)} of {len(counted)}",
        f"{sum(one.wrong_digits for one in counted)} of {sum(one.digits for one in counted)}",
        f"{100 * wer:.0f}%",
        f"{median(seconds for _, seconds in said):.1f} s",
    ]
    return f"| {' | '.join(cells)} |"


def main(argv: Sequence[str], recordings: Path = RECORDINGS) -> int:
    sentences = load(Sentence, SENTENCES)
    if "record" in argv:
        record(sentences)
        return 0
    if missing := [s.id for s in sentences if not (recordings / f"{s.id}.wav").exists()]:
        raise SystemExit(f"no recording of {', '.join(missing)}: run it with `record` first")
    jiwer = cast(_Jiwer, cast(object, importlib.import_module("jiwer")))
    phone = recordings / "phone"
    phone.mkdir(exist_ok=True)
    for s in sentences:
        as_sent_by_a_phone(recordings / f"{s.id}.wav", phone / f"{s.id}.wav")
    folders: Mapping[str, Path] = {"as recorded": recordings, "phone": phone}
    columns = [
        "Model",
        "Sound",
        "Hint",
        "whole numbers",
        "wrong digits",
        "wrong words",
        "median for one",
    ]
    lines = [f"| {' | '.join(columns)} |", "|" + "---|" * len(columns)]
    every: list[str] = []
    for model in MODELS:
        for sound in SOUNDS:
            for hint in (None, HINT):
                files = [folders[sound] / f"{s.id}.wav" for s in sentences]
                said = transcripts(files, model, hint)
                name = (model, sound, "yes" if hint else "no")
                lines.append(row(name, sentences, said, jiwer))
                every += [
                    json.dumps([*name, s.id, heard(s, text).whole, text], ensure_ascii=False)
                    for s, (text, _) in zip(sentences, said, strict=True)
                ]
    _ = (recordings / "transcripts.jsonl").write_text("\n".join(every) + "\n", encoding="utf-8")
    print("\n".join(lines))
    print(f"\nEvery transcript: {recordings / 'transcripts.jsonl'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
