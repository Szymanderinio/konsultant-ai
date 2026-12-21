"""The commit-msg hook: conventional, English, no AI attribution.

Rules (docs/contributing.md):
- the subject is `<type>(<scope>)?!?: <subject>`, at most 72 characters;
- the message is in English: Polish diacritics are refused (model names have ASCII ids);
- no AI attribution: `Co-Authored-By` for an AI, "Generated with ... Claude", `Claude-Session:`.
Subjects git writes (merge, revert, reapply, fixup!) skip the subject rules only.
`git commit -v` appends the diff below a scissors line; from that line on is not the message.
Stdlib only: `python3 -I tools/git_hooks/commit_msg.py <message-file>`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

TYPES = "feat|fix|docs|test|refactor|perf|build|ci|chore"
SUBJECT = re.compile(rf"^({TYPES})(\([a-z0-9-]+\))?!?: \S.*$")
MAX_SUBJECT = 72
# Subjects git writes itself (merge, revert, autosquash); they skip only the subject rules.
GIT_MADE = ("Merge ", 'Revert "', 'Reapply "', "fixup! ", "amend! ", "squash! ")
POLISH = re.compile(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]")
SCISSORS = re.compile(r"(?m)^\S -{24} >8 -{24}$")
ATTRIBUTION = [
    re.compile(r"(?im)^co-authored-by:.*(claude|anthropic|openai|copilot|gpt|gemini)"),
    re.compile(r"(?i)generated with .*claude"),
    re.compile(r"(?im)^claude-session:"),
]


def problems(message: str) -> list[str]:
    message = SCISSORS.split(message, maxsplit=1)[0]
    lines = [ln for ln in message.splitlines() if not ln.startswith("#")]
    subject = next((ln for ln in lines if ln.strip()), "")
    found: list[str] = []
    if not subject.startswith(GIT_MADE):
        if not SUBJECT.match(subject):
            found.append(f"subject must be `<type>(<scope>): <subject>`, type one of {TYPES}")
        if len(subject) > MAX_SUBJECT:
            found.append(f"subject is {len(subject)} characters; at most {MAX_SUBJECT}")
    body = "\n".join(lines)
    if POLISH.search(body):
        found.append("commit messages are in English (Polish characters found)")
    if any(p.search(body) for p in ATTRIBUTION):
        found.append("no AI attribution lines (Co-Authored-By, Generated with, Claude-Session)")
    return found


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: commit_msg.py <message-file>", file=sys.stderr)
        return 2
    found = problems(Path(sys.argv[1]).read_text(encoding="utf-8"))
    for problem in found:
        print(f"commit-msg: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
