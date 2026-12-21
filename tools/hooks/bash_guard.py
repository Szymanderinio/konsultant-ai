"""Claude Code PreToolUse guard for Bash commands.

Reads one hook payload (JSON on stdin), splits the command into simple commands and:

- refuses (exit 2, reason on stderr, which Claude Code shows to the agent) commands that
  break a repo rule: staging everything (`git add -A|-u|.|:/|*`, `git commit -a`, `git commit .`),
  rewriting or deleting pushed history (`push --force`, `-f`, `+refspec`, `--delete`, `--mirror`),
  skipping or disabling the git hooks (`--no-verify` and its prefixes, `commit -n`, `core.hooksPath`
  in `-c`, `--config-env`, `git config` or a `GIT_CONFIG_*` variable) and reading a secrets file
  (`.env`, `.env.*` other than `.env.example`, also as a glob, a redirect or inside inline code);
- asks the user first (exit 0 with `permissionDecision: "ask"`) before paid GPU time
  (`runpodctl pod create|start`, `runpodctl serverless create`: the commands in the runpodctl
  README, github.com/runpod/runpodctl, read 2026-12-21) and before git commands that destroy
  uncommitted work (`reset --hard`, `clean -f`, `branch -D`, `stash drop|clear`).

It resolves what a command really runs: a path (`/usr/bin/git`), wrappers with their options
(`env -i`, `nice -n 5`, `timeout 60`, `uv run`), `sh -c` / `bash -lc` / `eval` bodies, `$(...)` and
backticks outside single quotes, unquoted heredoc bodies, and text piped or redirected into a shell
or an interpreter. Heredoc bodies fed to other programs (a commit message) are data and are skipped.
It stops mistakes, not an adversary: docs/decisions/0005-agent-guardrails.md lists what it misses.

Any input it does not understand passes (exit 0): a bug here must never block the work.
Stdlib only, so it runs as `python3 -I tools/hooks/bash_guard.py`.
"""

from __future__ import annotations

import fnmatch
import json
import os.path
import re
import shlex
import sys
from typing import cast

OPERATORS = ";&|()<>"
SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\2")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
DURATION = re.compile(r"[\d.]+[smhd]?")
SECRET_FILE = re.compile(r"(^|/)\.env(\.(?!example$)[^/\s]+)?$")
SECRET_IN_CODE = re.compile(r"\.env(?![.\w]*example)\b")
INTERPRETER = re.compile(r"python[\d.]*|node|ruby|perl|deno|bun")
SHELL_CODE_FLAG = re.compile(r"-[A-Za-z]*c[A-Za-z]*")

WRAPPERS = {
    "env", "command", "exec", "nohup", "time", "builtin", "nice", "sudo", "xargs", "timeout",
    "stdbuf", "caffeinate",
}  # fmt: skip
KEYWORDS = {"{", "}", "!", "if", "then", "else", "elif", "do", "while", "until"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
DECLARE = {"export", "declare", "typeset", "local", "readonly"}
# These take a file name but never print its content; `cp` writes to its last argument.
NAMES_ONLY = {"ls", "test", "[", "touch", "stat", "file", "rm", "chmod", "echo", "printf"}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "sed", "awk"}
GIT_NAMES_ONLY = {"check-ignore", "status", "ls-files", "rm"}
KNOWN = {"git", "runpodctl", "eval", "cat"} | WRAPPERS | SHELLS | PATTERN_FIRST | DECLARE
# The runpodctl docs/ folder lists both the current and the legacy (`create pod`) forms.
PAID_RUNPOD = {
    ("pod", "create"), ("pod", "start"), ("serverless", "create"),
    ("create", "pod"), ("create", "pods"), ("start", "pod"),
}  # fmt: skip
# Options of these subcommands that take a value: `-m -a` is a message "-a", not the -a flag.
VALUE_OPTIONS: dict[str, tuple[set[str], set[str]]] = {
    "commit": (set("mFcCt"), {"--message", "--file", "--author", "--date", "--template",
                              "--reuse-message", "--reedit-message", "--fixup", "--squash",
                              "--trailer", "--cleanup"}),
    "add": (set[str](), {"--chmod", "--pathspec-from-file"}),
    "push": (set("o"), {"--push-option", "--repo", "--receive-pack", "--exec"}),
}  # fmt: skip
MAX_DEPTH = 5

SECRET_REASON = "reads or writes a secrets file; read .env.example for the variable names"  # noqa: S105
HOOKS_REASON = "skips or moves the git hooks; fix what the hook reports instead"


def outside_single_quotes(text: str) -> str:
    """The text with single-quoted parts blanked: `$(...)` inside them is literal."""
    out: list[str] = []
    in_single = in_double = escaped = False
    for ch in text:
        if in_single:
            in_single = ch != "'"
            out.append(ch if ch == "'" else " ")
            continue
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch == '"':
            in_double = not in_double
        elif ch == "'" and not in_double:
            in_single = True
        out.append(ch)
    return "".join(out)


def strip_heredocs(command: str) -> tuple[str, list[tuple[str, bool]]]:
    """(command without heredoc bodies, [(body, delimiter was quoted)])."""
    lines = command.split("\n")
    kept: list[str] = []
    bodies: list[tuple[str, bool]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        markers = cast(list[tuple[str, str, str]], HEREDOC.findall(line))
        kept.append(HEREDOC.sub(" ", line))
        for dash, quote, word in markers:
            body: list[str] = []
            while i < len(lines):
                current = lines[i]
                i += 1
                if (current.lstrip("\t") if dash else current) == word:
                    break
                body.append(current)
            bodies.append(("\n".join(body), bool(quote)))
    return "\n".join(kept), bodies


def substitutions(text: str) -> list[str]:
    return [m.group(1) or m.group(2) or "" for m in SUBSTITUTION.finditer(text)]


def split_argvs(command: str) -> list[list[str]]:
    """Split on shell operators outside quotes; a quoted `(` or `;` stays part of its word."""
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=OPERATORS)
    lexer.whitespace_split = True
    argvs: list[list[str]] = [[]]
    for token in lexer:
        if token and set(token) <= set(OPERATORS):
            argvs.append([])
        else:
            argvs[-1].append(token)
    return [argv for argv in argvs if argv]


def is_known(token: str) -> bool:
    name = os.path.basename(token)
    return name in KNOWN or bool(INTERPRETER.fullmatch(name))


def after_wrapper(rest: list[str], assignments: list[str]) -> list[str]:
    """What a wrapper runs: the first known program, else the first plain word after options."""
    start = next((i for i, t in enumerate(rest) if is_known(t)), None)
    if start is None:
        start = next(
            (
                i
                for i, t in enumerate(rest)
                if not t.startswith("-") and not ASSIGNMENT.match(t) and not DURATION.fullmatch(t)
            ),
            len(rest),
        )
    assignments.extend(t for t in rest[:start] if ASSIGNMENT.match(t))
    return rest[start:]


def resolve(argv: list[str]) -> tuple[list[str], list[str]]:
    """(variable assignments, the command really run) with wrappers removed, argv[0] a basename."""
    assignments: list[str] = []
    while argv:
        name = os.path.basename(argv[0])
        if ASSIGNMENT.match(argv[0]):
            assignments.append(argv[0])
            argv = argv[1:]
        elif name in KEYWORDS:
            argv = argv[1:]
        elif name in WRAPPERS:
            argv = after_wrapper(argv[1:], assignments)
        elif name == "uv" and argv[1:2] == ["run"]:
            argv = after_wrapper(argv[2:], assignments)
        else:
            return assignments, [name, *argv[1:]]
    return assignments, []


def is_secret(token: str) -> bool:
    for candidate in {token, token.rsplit("=", 1)[-1]}:
        name = os.path.basename(candidate)
        if SECRET_FILE.search(candidate):
            return True
        if set("*?[") & set(name) and name.startswith(".") and fnmatch.fnmatchcase(".env", name):
            return True
    return False


def short_flags(args: list[str]) -> set[str]:
    """Single-letter flags, including bundled ones: `-am` gives {"a", "m"}."""
    return {c for a in args if re.fullmatch(r"-[A-Za-z]+", a) for c in a[1:]}


def is_prefix(arg: str, option: str, shortest: int) -> bool:
    """git accepts any unambiguous prefix of a long option: `--no-verif` is `--no-verify`."""
    return len(arg) >= shortest and option.startswith(arg)


def whole_tree(arg: str) -> bool:
    """A pathspec that covers the whole repo from its root."""
    if arg in {"*", ":", ":/"} or arg.startswith(":(top"):
        return True
    path = arg[2:] if arg.startswith(":/") else arg
    return os.path.normpath(path) == "."


def git_subcommand(argv: list[str]) -> tuple[str, list[str], list[str]] | None:
    """(subcommand, its args, git's global options) for a git call, skipping `-C dir` etc."""
    if not argv or argv[0] != "git":
        return None
    global_opts: list[str] = []
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        global_opts.append(argv[i])
        if argv[i] in {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"}:
            global_opts.extend(argv[i + 1 : i + 2])
            i += 1
        i += 1
    if i >= len(argv):
        return None
    return argv[i], argv[i + 1 :], global_opts


def touches_hooks_path(args: list[str]) -> bool:
    return any("core.hookspath" in a.lower() for a in args)


def parse_options(sub: str, args: list[str]) -> tuple[set[str], list[str], list[str]]:
    """(short flags, long options, positional args) of a git subcommand, skipping option values."""
    letters, longs = VALUE_OPTIONS.get(sub, (set[str](), set[str]()))
    flags: set[str] = set()
    long_opts: list[str] = []
    positional: list[str] = []
    skip = False
    for i, arg in enumerate(args):
        if skip:
            skip = False
        elif arg == "--":
            positional += args[i + 1 :]
            break
        elif arg.startswith("--"):
            long_opts.append(arg)
            skip = arg in longs
        elif re.fullmatch(r"-[A-Za-z]+", arg):
            for j, letter in enumerate(arg[1:]):
                flags.add(letter)
                if letter in letters:  # the rest of the word, or else the next arg, is its value
                    skip = j == len(arg) - 2
                    break
        else:
            positional.append(arg)
    return flags, long_opts, positional


def stages_everything(args: list[str]) -> bool:
    flags, long_opts, positional = parse_options("add", args)
    long_forms = (("--all", 4), ("--update", 4), ("--no-ignore-removal", 6))
    return (
        bool({"A", "u"} & flags)
        or any(is_prefix(a, opt, n) for a in long_opts for opt, n in long_forms)
        or any(whole_tree(a) for a in positional)
    )


def commits_everything(args: list[str]) -> bool:
    flags, long_opts, positional = parse_options("commit", args)
    return (
        bool({"a", "n"} & flags)
        or any(is_prefix(a, "--all", 4) for a in long_opts)
        or any(whole_tree(a) for a in positional)
    )


def pushes_destructively(args: list[str]) -> bool:
    flags, long_opts, positional = parse_options("push", args)
    return (
        bool({"f", "d"} & flags)
        or any(a.startswith("--for") for a in long_opts)
        or any(is_prefix(a, "--delete", 4) or is_prefix(a, "--mirror", 4) for a in long_opts)
        or any(a.startswith(("+", ":")) for a in positional)
    )


def git_refusal(sub: str, args: list[str], global_opts: list[str]) -> str | None:
    if touches_hooks_path(global_opts) or any(is_prefix(a, "--no-verify", 8) for a in args):
        return HOOKS_REASON
    reads_config = {"--get", "get", "--get-all", "--list", "-l"} & set(args)
    if sub == "config" and touches_hooks_path(args) and not reads_config:
        return HOOKS_REASON
    if sub in {"add", "stage"} and stages_everything(args):
        return "stages everything; name the files: git add <path> ..."
    if sub == "commit" and commits_everything(args):
        return "commits everything or skips hooks; stage named files, then `git commit -m`"
    if sub == "push" and pushes_destructively(args):
        return "rewrites or deletes pushed history; push a new commit instead"
    if sub not in GIT_NAMES_ONLY and any(is_secret(a) for a in args):
        return SECRET_REASON
    return None


def file_operands(argv: list[str]) -> list[str]:
    """The arguments a command may read as files (a grep pattern is not one)."""
    name, args = argv[0], argv[1:]
    if name in NAMES_ONLY:
        return []
    if name == "cp":
        return args[:-1]
    if name in PATTERN_FIRST:
        # With -e the patterns are option values; with -f they come from a file, which is read.
        if any(a in {"-e", "--regexp", "-f", "--file"} for a in args):
            patterns = {i + 1 for i, a in enumerate(args) if a in {"-e", "--regexp"}}
            return [a for i, a in enumerate(args) if i not in patterns]
        plain = [i for i, a in enumerate(args) if not a.startswith("-") and not a.isdigit()]
        return [a for i, a in enumerate(args) if not plain or i != plain[0]]
    return args


def assignment_refusal(assignments: list[str]) -> str | None:
    for item in assignments:
        _, _, value = item.partition("=")
        if "core.hookspath" in value.lower():
            return HOOKS_REASON
        if is_secret(value):
            return SECRET_REASON
    return None


def refusal(argv: list[str]) -> str | None:
    git = git_subcommand(argv)
    if git is not None:
        return git_refusal(*git)
    if is_secret(argv[0]) or any(is_secret(a) for a in file_operands(argv)):
        return SECRET_REASON
    if INTERPRETER.fullmatch(argv[0]) and any(SECRET_IN_CODE.search(a) for a in argv[1:]):
        return SECRET_REASON
    if argv[0] in DECLARE:
        return assignment_refusal(argv[1:])
    return None


def needs_approval(argv: list[str]) -> str | None:
    args = argv[1:]
    pairs = {tuple(args[i : i + 2]) for i in range(len(args))}
    if argv[0] == "runpodctl" and pairs & PAID_RUNPOD:
        return "starts paid GPU time: confirm the cost estimate with the user first"
    git = git_subcommand(argv)
    if git is None:
        return None
    sub, args, _ = git
    if (
        (sub == "reset" and "--hard" in args)
        or (sub == "clean" and ("f" in short_flags(args) or "--force" in args))
        or (sub == "branch" and "D" in short_flags(args))
        or (sub == "stash" and args[:1] in (["drop"], ["clear"]))
    ):
        return "destroys uncommitted or unmerged work: confirm with the user first"
    return None


def shell_code(argv: list[str]) -> str | None:
    """The code of `sh -c CODE` (also `bash -lc`, `bash -o pipefail -c`); None without `-c`."""
    i = 1
    while i < len(argv):
        arg = argv[i]
        if SHELL_CODE_FLAG.fullmatch(arg):
            return argv[i + 1] if i + 1 < len(argv) else ""
        if arg in {"-o", "+o"}:
            i += 1
        elif arg == "--" or not arg.startswith(("-", "+")):
            return None
        i += 1
    return None


def reads_stdin(argv: list[str]) -> bool:
    args = argv[1:]
    return "-" in args or all(a.startswith("-") for a in args)


def blocked(argv: list[str], reason: str) -> str:
    return f"Blocked by tools/hooks/bash_guard.py: `{' '.join(argv)}` {reason}."


def inspect(argv: list[str], fed: list[str], nested: list[str]) -> tuple[str | None, str | None]:
    """(refusal, ask) for one resolved command; code it runs (`sh -c`, `eval`) goes to `nested`.

    `fed` is what a shell or interpreter reading stdin may get: the rest of the line and heredocs.
    """
    if argv[0] in SHELLS:
        code = shell_code(argv)
        if code is not None:
            nested.append(code)
        elif reads_stdin(argv):
            nested.extend(fed)
        return None, None
    if argv[0] == "eval":
        nested.append(" ".join(argv[1:]))
        return None, None
    reads_code = INTERPRETER.fullmatch(argv[0]) and reads_stdin(argv)
    if reads_code and any(SECRET_IN_CODE.search(t) for t in fed):
        return SECRET_REASON, None
    return refusal(argv), needs_approval(argv)


def check(command: str, depth: int = 0) -> tuple[str | None, list[str]]:
    """(refusal message or None, reasons to ask) for one command string, recursively."""
    if depth > MAX_DEPTH:
        return None, []
    text, bodies = strip_heredocs(command)
    nested = substitutions(outside_single_quotes(text))
    nested += [s for body, quoted in bodies if not quoted for s in substitutions(body)]
    try:
        argvs = split_argvs(text)
    except ValueError:  # unbalanced quotes: let it through rather than guess
        argvs = []
    asks: list[str] = []
    for raw in argvs:
        assignments, argv = resolve(raw)
        fed = [t for other in argvs if other is not raw for t in other]
        fed += [body for body, _ in bodies]
        reason, ask = assignment_refusal(assignments), None
        if not reason and argv:
            reason, ask = inspect(argv, fed, nested)
        if reason:
            return blocked(raw, reason), []
        if ask:
            asks.append(ask)
    for inner in nested:
        reason, inner_asks = check(inner, depth + 1)
        if reason:
            return reason, []
        asks += inner_asks
    return None, asks


def decide(command: str) -> tuple[int, str]:
    """(exit code, output): 2 with a reason refuses, 0 with JSON asks, (0, "") allows."""
    reason, asks = check(command)
    if reason:
        return 2, reason
    if asks:
        out = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": "; ".join(dict.fromkeys(asks)),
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
