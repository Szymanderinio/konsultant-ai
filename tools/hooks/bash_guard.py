"""Claude Code PreToolUse guard for Bash commands.

Reads one hook payload (JSON on stdin), splits the command into simple commands and:

- refuses (exit 2, reason on stderr, which Claude Code shows to the agent) commands that
  break a repo rule: staging everything (`git add -A` / `.` / `--all`, `git commit -a`),
  rewriting pushed history (`push --force`, `-f`, `+refspec`), skipping the git hooks
  (`--no-verify`, `commit -n`, `-c core.hooksPath=`) and printing a secret file (`.env`, `.env.*`
  other than `.env.example`, through cat, less, head, tail, grep, sed, awk, source...);
- asks the user first (exit 0 with `permissionDecision: "ask"`) before a command that starts paid
  GPU time (`runpodctl create|start`): docs/spec.md, "Costs".

Any input it does not understand passes (exit 0): a bug here must never block the work.
`.claude/settings.json` `permissions.deny` is the cheap first line; this hook catches the
disguised forms (`git -C x add -A`, `FOO=1 git commit -am m`, `bash -c "cat .env"`).
Stdlib only, so it runs as `python3 -I tools/hooks/bash_guard.py`.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from collections.abc import Iterator
from typing import cast

SEPARATORS = re.compile(r"\|\||&&|[;|&\n()`]|\$\(")
WRAPPERS = {"env", "command", "exec", "nohup", "time", "builtin", "nice", "sudo", "xargs"}
SHELLS = {"sh", "bash", "zsh"}
READERS = {
    "cat", "less", "more", "head", "tail", "bat", "grep", "rg", "sed", "awk", "source", ".",
    "cp", "base64", "xxd", "od", "strings", "open", "subl", "code", "nl", "sort", "uniq",
}  # fmt: skip
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
SECRET_FILE = re.compile(r"(^|/)\.env(\.(?!example$)[^/\s]+)?$")


def simple_commands(command: str) -> Iterator[list[str]]:
    """Each simple command as argv, with `sh -c "..."` strings checked as commands too."""
    for part in SEPARATORS.split(command):
        try:
            argv = shlex.split(part, comments=True)
        except ValueError:
            continue
        while argv and (ASSIGNMENT.match(argv[0]) or argv[0] in WRAPPERS):
            argv = argv[1:]
        if not argv:
            continue
        if argv[0] in SHELLS and "-c" in argv[1:-1]:
            yield from simple_commands(argv[argv.index("-c") + 1])
            continue
        if argv[0] == "eval":
            yield from simple_commands(" ".join(argv[1:]))
            continue
        yield argv


def git_subcommand(argv: list[str]) -> tuple[str, list[str], list[str]] | None:
    """(subcommand, its args, git's global options) for a git call, skipping `-C dir` etc."""
    if not argv or argv[0] != "git":
        return None
    global_opts: list[str] = []
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        global_opts.append(argv[i])
        if argv[i] in {"-C", "-c", "--git-dir", "--work-tree"} and i + 1 < len(argv):
            global_opts.append(argv[i + 1])
            i += 1
        i += 1
    if i >= len(argv):
        return None
    return argv[i], argv[i + 1 :], global_opts


def short_flags(args: list[str]) -> set[str]:
    """Single-letter flags, including bundled ones: `-am` gives {"a", "m"}."""
    return {c for a in args if re.fullmatch(r"-[A-Za-z]+", a) for c in a[1:]}


def git_refusal(sub: str, args: list[str], global_opts: list[str]) -> str | None:
    if any(o.startswith("core.hooksPath") for o in global_opts) or "--no-verify" in args:
        return "skips the git hooks; fix what the hook reports instead"
    if sub == "add" and ({"-A", "--all", ".", ":/"} & set(args) or "A" in short_flags(args)):
        return "stages everything; name the files: git add <path> ..."
    if sub == "commit" and ("--all" in args or {"a", "n"} & short_flags(args)):
        return "commit -a stages everything and -n skips hooks; stage named files, then commit"
    if sub == "push" and (
        any(a.startswith("--force") for a in args)
        or "f" in short_flags(args)
        or any(a.startswith("+") for a in args)
    ):
        return "rewrites pushed history; push a new commit instead"
    return None


def refusal(argv: list[str]) -> str | None:
    git = git_subcommand(argv)
    if git is not None:
        return git_refusal(*git)
    # `cp` reads its sources only; the last argument is where it writes.
    sources = argv[1:-1] if argv[0] == "cp" else argv[1:]
    if argv[0] in READERS and any(SECRET_FILE.search(a) for a in sources):
        return "prints a secrets file; read .env.example for the variable names"
    return None


def needs_approval(argv: list[str]) -> str | None:
    if argv[0] == "runpodctl" and len(argv) > 1 and argv[1] in {"create", "start"}:
        return "starts paid GPU time: confirm the cost estimate with the user first"
    return None


def decide(command: str) -> tuple[int, str]:
    """(exit code, output): 2 with a reason refuses, 0 with JSON asks, (0, "") allows."""
    asks: list[str] = []
    for argv in simple_commands(command):
        reason = refusal(argv)
        if reason:
            return 2, f"Blocked by tools/hooks/bash_guard.py: `{' '.join(argv)}` {reason}."
        ask = needs_approval(argv)
        if ask:
            asks.append(ask)
    if asks:
        out = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": "; ".join(asks),
            }
        }
        return 0, json.dumps(out)
    return 0, ""


def main() -> int:
    try:
        payload = cast(dict[str, dict[str, object]], json.load(sys.stdin))
        command = payload["tool_input"]["command"]
    except (ValueError, KeyError, TypeError):
        return 0
    if not isinstance(command, str):
        return 0
    code, out = decide(command)
    if code == 2:
        print(out, file=sys.stderr)
    elif out:
        print(out)
    return code


if __name__ == "__main__":
    sys.exit(main())
