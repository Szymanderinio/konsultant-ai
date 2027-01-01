"""Claude Code PreToolUse guard for Bash commands.

Reads one hook payload (JSON on stdin), splits the command into simple commands and:

- refuses (exit 2, reason on stderr, which Claude Code shows to the agent) commands that
  break a repo rule: staging everything (`git add -A|-u|.|:/|*`, `git commit -a`, `git commit .`),
  rewriting or deleting pushed history (`push --force`, `-f`, `+refspec`, `--delete`, `--mirror`),
  skipping or disabling the git hooks (`--no-verify` and its prefixes, `commit -n`, `core.hooksPath`
  in `-c`, `--config-env`, `git config` or a `GIT_CONFIG_*` variable), reading a secrets file
  (`.env`, `.env.*` other than `.env.example`, also as a glob, a redirect or inside inline code)
  and letting Python import from a folder where a file has the name of a module of Python itself
  (`PYTHONPATH`, the folder of the script, or the folder of the shell for `-c` and `-m`): that
  file then runs in its place;
- asks the user first (exit 0 with `permissionDecision: "ask"`) before paid GPU time
  (`runpodctl pod create|start`, `runpodctl serverless create` and the legacy `create|start pod`,
  all in the runpodctl docs/ folder, github.com/runpod/runpodctl, read 2026-12-21) and before git
  commands that throw away work: `reset --hard`, `clean -f`, `branch -D`, `stash drop|clear`,
  `restore` of the working tree, `checkout -- | . | -f | <rev> <path> | --ours|--theirs`,
  `switch -f|--discard-changes`, and before anything that puts code on GitHub: `git push`,
  `gh pr create|merge`, a merge through `gh api`.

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
# `(?<!\w)`: `process.env` and `os.environ` are not a file.
SECRET_IN_CODE = re.compile(r"(?<!\w)\.env(?![.\w]*example)\b")
INTERPRETER = re.compile(r"python[\d.]*|node|ruby|perl|deno|bun")
SHELL_CODE_FLAG = re.compile(r"-[A-Za-z]*c[A-Za-z]*")
VARIABLE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")

WRAPPERS = {
    "env", "command", "exec", "nohup", "time", "builtin", "nice", "sudo", "xargs", "timeout",
    "stdbuf", "caffeinate",
}  # fmt: skip
KEYWORDS = {"{", "}", "!", "if", "then", "else", "elif", "do", "while", "until"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
DECLARE = {"export", "declare", "typeset", "local", "readonly"}
# These take a file name but never print its content; `cp` writes to its last argument.
NAMES_ONLY = {"ls", "test", "[", "[[", "touch", "stat", "file", "rm", "chmod", "echo", "printf"}
PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "sed", "awk"}
GIT_NAMES_ONLY = {"check-ignore", "status", "ls-files", "rm", "log"}
KNOWN = {"git", "gh", "runpodctl", "eval", "cat"} | WRAPPERS | SHELLS | PATTERN_FIRST | DECLARE
# The runpodctl docs/ folder lists both the current and the legacy (`create pod`) forms.
PAID_RUNPOD = {
    ("pod", "create"), ("pod", "start"), ("serverless", "create"),
    ("create", "pod"), ("create", "pods"), ("start", "pod"),
}  # fmt: skip
# `pr create` pushes the branch too; `pr new` is its other name.
GH_PUBLISHES = {
    ("pr", "create"), ("pr", "new"), ("pr", "merge"), ("pr", "update-branch"), ("pr", "revert"),
    ("repo", "create"), ("repo", "sync"), ("release", "create"), ("release", "upload"),
    ("gist", "create"),
}  # fmt: skip
# Written through the API: a merge, a new pull request, a file, a branch. The text of a pull
# request (`pulls/8`) and its labels put no code on GitHub.
GH_CODE = re.compile(
    r"/(pulls(/[^/]+/(merge|update-branch))?|merges|merge-upstream|contents/.+|git/.+)/?$"
    + r"|^/?gists$|(merge|enable|create)PullRequest|createCommitOnBranch"
)
GH_FIELD = re.compile(r"-[fF]|--(raw-)?field|--input")  # with one of these `gh api` sends a POST
# Options of these subcommands that take a value: `-m -a` is a message "-a", not the -a flag.
VALUE_OPTIONS: dict[str, tuple[set[str], set[str]]] = {
    "commit": (set("mFcCt"), {"--message", "--file", "--author", "--date", "--template",
                              "--reuse-message", "--reedit-message", "--fixup", "--squash",
                              "--trailer", "--cleanup"}),
    "add": (set[str](), {"--chmod", "--pathspec-from-file"}),
    "push": (set("o"), {"--push-option", "--repo", "--receive-pack", "--exec"}),
    "checkout": (set("bB"), {"--orphan"}),
    "log": (set("SG"), {"--grep", "--author", "--committer", "--format", "--pretty"}),
    "grep": (set("ef"), set[str]()),
}  # fmt: skip
MAX_DEPTH = 5

SECRET_REASON = "reads or writes a secrets file; read .env.example for the variable names"  # noqa: S105
PUSH_REASON = "puts code on GitHub: only the owner confirms a push"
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


def normalize(text: str) -> str:
    """Drop `#` comments and backslash-newlines the way bash does, outside quotes.

    shlex would start a comment at any `#` (`issue#12 && git add -A` hid the `git add`), and a
    backslash-newline is deleted, not turned into a space (`git add -\\` + `A` is `git add -A`).
    """
    out: list[str] = []
    quote = ""
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\" and quote == '"' and i + 1 < len(text):
                out.append(text[i : i + 2])
                i += 2
                continue
            quote = "" if ch == quote else quote
            out.append(ch)
        elif ch == "\\" and i + 1 < len(text):
            if text[i + 1] != "\n":  # backslash-newline joins the lines
                out.append(text[i : i + 2])
            i += 2
            continue
        elif ch in "'\"":
            quote = ch
            out.append(ch)
        elif ch == "#" and (not out or out[-1][-1:] in " \t\n;&|()<>"):
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def substitutions(text: str) -> list[str]:
    return [m.group(1) or m.group(2) or "" for m in SUBSTITUTION.finditer(text)]


def split_argvs(command: str) -> list[list[str]]:
    """Split on shell operators outside quotes; a quoted `(` or `;` stays part of its word."""
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=OPERATORS)
    lexer.whitespace_split = True
    lexer.commenters = ""  # `normalize` already dropped the comments bash would drop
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
    """What a wrapper runs: the first known program, else the first plain word after options.

    The wrapper's own arguments go to `assignments` too, so `uv run --env-file .env` is checked."""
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
    assignments.extend(t if ASSIGNMENT.match(t) else f"_={t}" for t in rest[:start])
    return rest[start:]


def resolve(argv: list[str]) -> tuple[list[str], list[str]]:
    """(assignments and wrapper arguments, the command really run); argv[0] is a basename."""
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
            # The folder of a script says what it can import.
            return assignments, [argv[0] if name.endswith(".py") else name, *argv[1:]]
    return assignments, []


def is_secret(token: str) -> bool:
    """`.env`, also as `--env-file=.env`, `HEAD:.env` or a glob that matches it."""
    for candidate in {token, token.rsplit("=", 1)[-1], token.rsplit(":", 1)[-1]}:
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
        elif arg.startswith("-") and arg != "-":  # a short option with its value attached: -S.env
            continue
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


def moves_hooks(args: list[str]) -> bool:
    """`git config` writing core.hooksPath to anything but the repo's `.githooks`."""
    if not touches_hooks_path(args):
        return False
    positional = [a for a in args if not a.startswith("-")]
    if positional[:1] in (["get"], ["list"]):
        return False
    verb = positional[:1] in (["set"], ["unset"])
    unset = any(a.startswith("--unset") for a in args) or positional[:1] == ["unset"]
    writes = unset or verb or len(positional) >= 2 or bool({"--add", "--replace-all"} & set(args))
    return writes and (unset or positional[-1:] != [".githooks"])


# Git options whose value is text (a message, a search pattern, a ref), never a file name.
GIT_TEXT_OPTIONS = {
    "-m", "--message", "-S", "-G", "--grep", "-e", "--regexp", "--author", "--committer",
    "--format", "--pretty", "--date", "--trailer", "-c", "-C", "--fixup", "--squash",
}  # fmt: skip


def git_file_args(sub: str, args: list[str]) -> list[str]:
    """Every git argument that may name a file: positionals, `-F x`, `--file=x`, `-Fx`."""
    out: list[str] = []
    skip = False
    pattern_first = sub == "grep" and not {"-e", "-f", "--regexp", "--file"} & set(args)
    for i, arg in enumerate(args):
        if skip:
            skip = False
        elif arg == "--":
            out += args[i + 1 :]
            break
        elif arg in GIT_TEXT_OPTIONS:
            skip = True
        elif arg.split("=", 1)[0] in GIT_TEXT_OPTIONS or arg[:2] in {"-m", "-S", "-G", "-e"}:
            continue
        elif pattern_first and not arg.startswith("-"):
            pattern_first = False
        else:
            out.append(arg)
            if re.fullmatch(r"-[A-Za-z].+", arg):  # a short option with its value attached
                out.append(arg[2:])
    return out


def git_refusal(sub: str, args: list[str], global_opts: list[str]) -> str | None:
    if touches_hooks_path(global_opts) or any(is_prefix(a, "--no-verify", 8) for a in args):
        return HOOKS_REASON
    if sub == "config" and moves_hooks(args):
        return HOOKS_REASON
    if sub in {"add", "stage"} and stages_everything(args):
        return "stages everything; name the files: `git add <path>`"
    if sub == "commit" and commits_everything(args):
        return "commits everything or skips hooks; stage named files, then `git commit -m`"
    if sub == "push" and pushes_destructively(args):
        return "rewrites or deletes pushed history; push a new commit instead"
    if sub not in GIT_NAMES_ONLY and any(is_secret(a) for a in git_file_args(sub, args)):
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
        args = [a for a in args if not a.startswith(("--exclude", "--include"))]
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


class Shell:
    """What the earlier commands of the line set: the folder and the variables."""

    def __init__(self) -> None:
        self.folder: str = os.getcwd()
        self.names: dict[str, str] = dict(os.environ)

    def path(self, text: str) -> str:
        def value(found: re.Match[str]) -> str:
            name = found[1] or found[2]
            return self.folder if name == "PWD" else self.names.get(name, "")

        return os.path.join(self.folder, os.path.expanduser(VARIABLE.sub(value, text)))

    def after(self, assignments: list[str], argv: list[str]) -> None:
        if argv[:1] == ["cd"] and len(argv) > 1:
            self.folder = self.path(argv[1])
        for item in [] if argv and argv[0] not in DECLARE else [*assignments, *argv[1:]]:
            name, _, value = item.partition("=")
            self.names[name] = VARIABLE.sub(lambda m: self.names.get(m[1] or m[2], ""), value)


def python_start(args: list[str]) -> tuple[set[str], str]:
    """The short options, and the script: "" for `-c`, `-m`, `-` or none."""
    flags: set[str] = set()
    rest = iter(args)
    for arg in rest:
        if arg[:2] in {"-X", "-W"}:  # with a value, in the same word or in the next
            _ = next(rest, None) if len(arg) == 2 else None
        elif not arg.startswith("-"):
            return flags, arg
        else:
            flags |= short_flags([arg])
            if arg == "-" or {"c", "m"} & flags:
                break
    return flags, ""


def import_folders(assignments: list[str], argv: list[str], shell: Shell) -> list[str]:
    """Where Python looks before its own modules: PYTHONPATH, then the folder of the script, or the
    folder of the shell when there is no script."""
    script = argv[0] if argv and argv[0].endswith(".py") else None
    flags: set[str] = set()
    if argv and argv[0].startswith("python") and script is None:
        flags, script = python_start(argv[1:])
    if "I" in flags:
        return []
    given = [*assignments, *(argv[1:] if argv and argv[0] in DECLARE else [])]
    paths = [item.partition("=")[2] for item in given if item.startswith("PYTHONPATH=")]
    folders = [shell.path(folder) for path in paths for folder in path.split(":") if folder]
    if script is not None and "P" not in flags:
        folders.append(os.path.dirname(shell.path(script)))
    return folders


def import_refusal(assignments: list[str], argv: list[str], shell: Shell) -> str | None:
    standard = cast(frozenset[str], getattr(sys, "stdlib_module_names", ()))  # from 3.10
    for folder in import_folders(assignments, argv, shell):
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for name in names:
            package = os.path.isfile(os.path.join(folder, name, "__init__.py"))
            if (package or name.endswith(".py")) and name.partition(".")[0] in standard:
                return (
                    f"lets Python import from {folder}, where {name} takes the place of a module of"
                    " Python and would run; rename it, or run the script with `python3 -I`"
                )
    return None


def greps_the_repo(argv: list[str]) -> bool:
    """A recursive grep over the repo root also reads the ignored `.env`."""
    if argv[0] not in {"grep", "egrep", "fgrep"}:
        return False
    args = argv[1:]
    recursive = bool({"r", "R"} & short_flags(args)) or any(
        a in {"--recursive", "--dereference-recursive"} for a in args
    )
    narrowed = any(
        (a.startswith("--include=") and not fnmatch.fnmatchcase(".env", a.split("=", 1)[1]))
        or (a.startswith("--exclude=") and fnmatch.fnmatchcase(".env", a.split("=", 1)[1]))
        for a in args
    )
    paths = [a for a in file_operands(argv) if not a.startswith("-")] or ["."]
    return recursive and not narrowed and any(covers_project(a) for a in paths)


def covers_project(path: str) -> bool:
    """The path is the project root or a folder above it (where `.env` lives)."""
    root = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    target = os.path.realpath(os.path.expandvars(os.path.expanduser(path)))
    return root == target or root.startswith(target.rstrip(os.sep) + os.sep)


def refusal(argv: list[str]) -> str | None:
    git = git_subcommand(argv)
    if git is not None:
        return git_refusal(*git)
    if greps_the_repo(argv):
        return "also reads .env; search with `rg` or `git grep`, which skip ignored files"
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
    if argv[0] == "gh" and gh_publishes(args):
        return PUSH_REASON
    git = git_subcommand(argv)
    if git is None:
        return None
    if git[0] == "push" or (git[0] == "subtree" and "push" in git[1]):
        return PUSH_REASON
    if destroys_work(git[0], git[1]):
        return "destroys uncommitted or unmerged work: confirm with the user first"
    return None


def gh_publishes(args: list[str]) -> bool:
    """`gh -R o/r pr merge 8` and `gh pr -R o/r merge 8` are the same command."""
    repo = {i + shift for i, a in enumerate(args) if a in {"-R", "--repo"} for shift in (0, 1)}
    words = [a for i, a in enumerate(args) if i not in repo and not a.startswith("-")]
    if words[:1] != ["api"]:
        return tuple(words[:2]) in GH_PUBLISHES
    method = re.search(r"(?:^| )(?:-[a-z]*X|--method)[ =]?(\S+)", " ".join(args))
    writes = method[1].upper() != "GET" if method else any(GH_FIELD.match(a) for a in args)
    return writes and any(GH_CODE.search(a) for a in args)


def destroys_work(sub: str, args: list[str]) -> bool:
    """reset --hard, clean -f, branch -D, stash drop|clear, restore, checkout --|.|-f, switch -f."""
    flags, long_opts, positional = parse_options(sub, args)

    def has(option: str, shortest: int) -> bool:
        return any(is_prefix(a, option, shortest) for a in long_opts)

    forced = "f" in flags or has("--force", 4)
    # if/elif, not `match`: the hook runs under the first `python3` on PATH, which can be 3.9.
    if sub == "reset":
        return has("--hard", 4)
    if sub == "clean":
        return forced
    if sub == "branch":
        return "D" in flags or (("d" in flags or has("--delete", 5)) and forced)
    if sub == "stash":
        return positional[:1] in (["drop"], ["clear"])
    if sub == "restore":
        staged_only = ("S" in flags or has("--staged", 4)) and not (
            "W" in flags or has("--worktree", 4)
        )
        return not staged_only
    if sub == "checkout":
        overwrites = len(positional) >= 2 or has("--ours", 4) or has("--theirs", 4)
        return "--" in args or forced or overwrites or any(whole_tree(a) for a in positional)
    if sub == "switch":
        return forced or has("--discard-changes", 4)
    return False


def shell_code(argv: list[str]) -> str | None:
    """The code of `sh -c CODE` (also `bash -lc`, `bash -o pipefail -c`); None without `-c`."""
    i = 1
    while i < len(argv):
        arg = argv[i]
        if SHELL_CODE_FLAG.fullmatch(arg):
            return argv[i + 1] if i + 1 < len(argv) else ""
        if re.fullmatch(r"[-+][A-Za-z]*o", arg):  # also joined: `bash -euo pipefail -c`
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
    text = normalize(text)
    nested = substitutions(outside_single_quotes(text))
    nested += [s for body, quoted in bodies if not quoted for s in substitutions(body)]
    try:
        argvs = split_argvs(text)
    except ValueError:  # unbalanced quotes: let it through rather than guess
        argvs = []
    asks: list[str] = []
    shell = Shell()
    for raw in argvs:
        assignments, argv = resolve(raw)
        fed = [t for other in argvs if other is not raw for t in other]
        fed += [body for body, _ in bodies]
        reason = assignment_refusal(assignments) or import_refusal(assignments, argv, shell)
        ask = None
        shell.after(assignments, argv)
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
