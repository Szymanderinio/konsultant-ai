"""The Bash guard: what it refuses, what it asks about, and what it must let through.

The allowed cases matter as much as the refused ones: a guard that blocks ordinary work gets
switched off.
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from tools.hooks.bash_guard import decide

ROOT = Path(__file__).resolve().parents[2]
GUARD = ROOT / "tools" / "hooks" / "bash_guard.py"
# Claude Code's own pattern for a multi-line commit message.
HEREDOC_COMMIT = """git commit -m "$(cat <<'EOF'
fix(guard): close bypasses

git add -A and cat .env are refused now
EOF
)\""""


def guard(stdin: str) -> subprocess.CompletedProcess[str]:
    """Run the hook the way Claude Code does: a separate process, the payload on stdin."""
    return subprocess.run(
        [sys.executable, "-I", str(GUARD)], input=stdin, capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize(
    "command",
    [
        "git add -A",
        "git add .",
        "git add --all src",
        "git -C ../other add -A",
        "FOO=1 git add -A",
        "git commit -am 'wip'",
        "git commit -m wip -a",
        "git commit --all -m wip",
        "git commit -n -m wip",
        "git commit -m wip --no-verify",
        "git -c core.hooksPath=/dev/null commit -m wip",
        "git -c core.hookspath=/dev/null commit -m wip",
        "git config core.hooksPath /dev/null",
        "git config --unset core.hooksPath",
        "git config --global CORE.HOOKSPATH x",
        "diff .env .env.example",
        "tac .env",
        "vim .env",
        "python3 -c \"print(open('.env').read())\"",
        "node -e \"require('fs').readFileSync('.env')\"",
        "git push --force origin main",
        "git push --force-with-lease",
        "git push -f",
        "git push origin +main",
        "make lint && git push -f",
        "cat .env",
        "head -5 ./.env",
        "grep KEY .env.local",
        'bash -c "cat .env"',
        "source .env && env",
        "cp .env /tmp/leak",
        "echo ok; less config/.env.prod",
        'echo "$(cat .env)"',
        "echo `head .env`",
        "x=$(git add -A)",
        # Prefixes git accepts for long options, and the other ways to move the hooks.
        "git commit --no-verif -m x",
        "git push --no-verif",
        "git --config-env=core.hooksPath=HP commit -m x",
        "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.hooksPath GIT_CONFIG_VALUE_0=x git commit",
        "export GIT_CONFIG_PARAMETERS=\"'core.hooksPath'='/dev/null'\"",
        # A path or a wrapper with options in front of the program.
        "/usr/bin/git push -f",
        "env -i git add -A",
        "nice -n 5 git push -f",
        "timeout 60 git push --force",
        "command -p git add -A",
        "uv run git add -A",
        "{ git add -A; }",
        "bash -lc 'cat .env'",
        "/bin/bash -c 'cat .env'",
        "bash -o pipefail -c 'git push -f'",
        "echo 'git push -f' | bash",
        "bash <<'EOF'\ngit push -f\nEOF",
        # Every way to read .env the reviewer found.
        "cat < .env",
        "cat<.env",
        "< .env cat",
        "cut -c1- .env",
        "cat .en?",
        "cat .env*",
        "cat .*",
        "git diff --no-index /dev/null .env",
        "uv run python -c \"print(open('.env').read())\"",
        "python3 -Ic \"print(open('.env').read())\"",
        "python3 - <<'EOF'\nprint(open('.env').read())\nEOF",
        "python3 <<< \"print(open('.env').read())\"",
        "F=.env; cat $F",
        "grep -f .env README.md",
        "sed -n 1p .env",
        # Staging everything through other spellings.
        "git stage -A",
        "git add ./",
        "git add '*'",
        "git add -- *",
        "git add -u",
        "git add --update",
        "git add :/",
        "git commit -m wip .",
        "git commit -m wip -- :/",
        "git commit --al -m wip",
        # Deleting pushed history.
        "git push origin --delete main",
        "git push origin :main",
        "git push --mirror",
        # Unbalanced-looking quotes that used to hide the whole command.
        'git commit -am "feat(api): x"',
        "git push -f origin main '(wip)'",
        'cat .env ")"',
        # A backslash line break joins one command.
        "git push \\\n  --force origin feat/x",
        'git commit \\\n  --no-verify -m "fix: x"',
        "git add \\\n  -A",
        # Code reached through eval and heredocs.
        'eval "git push -f"',
        "cat <<EOF\n$(git add -A)\nEOF",
        "git commit -F - <<-EOF\n\tfix: x\n\tEOF\ngit push -f",
        # Secret reads the second review found.
        "grep -rn ANTHROPIC_API_KEY .",
        "grep -r KEY",
        "git show :.env",
        "git show HEAD:.env",
        "uv run --env-file .env env",
        "git config set core.hooksPath /dev/null",
        # A `#` inside a word is not a comment; bash deletes backslash-newline without a space.
        "echo issue#12 && git add -A",
        "curl -s localhost:8000/docs#/health && git push -f origin main",
        "git add -\\\nA",
        # A .env named as the value of a git option that takes a file.
        "git add --pathspec-from-file=.env",
        "git diff --output=.env",
        "git commit -F .env",
        "git commit -F.env",
        "git commit --template=.env",
        "git grep -f .env x",
        "git config --file=.env --list",
        # A recursive grep that reaches the project root by another spelling.
        "grep -rn KEY ..",
        f"grep -rn KEY {ROOT}",
        'grep -rn KEY "$PWD"',
        "grep -rn --include='.env*' KEY .",
        "grep -rn --include='*' KEY .",
    ],
)
def test_refuses(command: str) -> None:
    code, reason = decide(command)
    assert code == 2, command
    assert "Blocked by tools/hooks/bash_guard.py" in reason


@pytest.mark.parametrize(
    "command",
    [
        "git add src/konsultant_ai/config.py tests/unit/test_health_api.py",
        "git commit -m 'feat(health): readiness'",
        "git log --oneline -5 -- .env.example",
        "cat .env.example",
        "cp .env.example .env",
        "uv run pytest -m integration",
        "grep -rn add_argument tools/",
        "echo 'git add -A is refused'",
        "docker compose up -d --wait",
        "git config user.name 'Kacper'",
        "diff .env.example docs/spec.md",
        "python3 -c \"print(open('.env.example').read())\"",
        "uv run python tools/docs_check.py",
        "runpodctl pod list",
        'git commit -m "fix(guard): handle (parens); and semicolons in messages"',
        'echo "$(date)"',
        # Heredoc bodies fed to git are a commit message, not commands.
        HEREDOC_COMMIT,
        "git commit -F - <<'EOF'\nfix: x\n\ngit push -f is refused now\nEOF",
        # A search pattern is not a file name.
        "grep -rn '.env' .gitignore docs/",
        "rg -n .env docs",
        "grep -e .env -rn docs",
        # Commands that only name the file.
        "ls -la .env",
        "test -f .env && echo present",
        "git check-ignore -q .env",
        "git rm --cached .env",
        "echo '$(git push -f)'",
        "gh pr checks 8",
        "gh pr view 8 --json commits",
        "gh api repos/o/r/pulls/8",
        "git log origin/main..HEAD --grep push",
        "git config --get core.hooksPath",
        "git log --oneline 2>&1",
        "/usr/bin/git status",
        "timeout 30 uv run pytest -q",
        "python3 -m pytest -k env",
        "git add docs/ tests/repo_tools/",
        # Option values are not flags: a message "and" or "-a" is not `-a`.
        "git commit -mand",
        "git commit -m feat -m -a",
        "git commit -m 'fix: x' -- tools/hooks/bash_guard.py",
        # Ordinary commands the second review found refused.
        "[[ -f .env ]] || cp .env.example .env",
        "git config core.hooksPath",
        "git config --show-origin core.hooksPath",
        "git config core.hooksPath .githooks",
        'git grep -n ".env"',
        'git log -S ".env" --oneline',
        'git commit -m "fix(guard): refuse cat ./.env"',
        'node -e "console.log(process.env.HOME)"',
        "python3 -c \"import os; print(os.environ.get('HOME'))\"",
        "git status .env",
        "grep -rn --exclude='.env*' KEY .",
        "grep -rn KEY src tests",
        'grep -rn ".env" --include=*.py .',
        "git log --all --oneline -- .env",
        'echo "a" # x; git add -A',
        "grep -r foo *",
        "git commit -mrefuse-cat-.env",
        "git checkout feat/x",
        "git restore --staged tools/hooks/bash_guard.py",
        "git switch -c feat/m1",
    ],
)
def test_allows(command: str) -> None:
    assert decide(command) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        "runpodctl pod create --image=vllm/vllm-openai --gpu-id=NVIDIA_RTX_5090",
        "runpodctl pod start abc123",
        "runpodctl serverless create",
    ],
)
def test_asks_before_paid_gpu_time(command: str) -> None:
    code, out = decide(command)
    assert code == 0
    decision = cast(dict[str, dict[str, str]], json.loads(out))["hookSpecificOutput"]
    assert decision["permissionDecision"] == "ask"
    assert "paid GPU" in decision["permissionDecisionReason"]


@pytest.mark.parametrize(
    "command",
    [
        "/usr/local/bin/runpodctl pod create --gpu-id=NVIDIA_RTX_5090",
        "timeout 600 runpodctl pod create",
        "env -u X runpodctl pod create",
        "runpodctl --apikey x pod start abc",
        "runpodctl create pod --gpuType x",
        "timeout 60 runpodctl create pods --podCount 2",
        "runpodctl start pod abc",
        "runpodctl \\\n  pod create --gpuType x",
        "bash -c 'runpodctl pod create'",
    ],
)
def test_asks_before_paid_gpu_time_behind_a_path_or_wrapper(command: str) -> None:
    code, out = decide(command)
    assert code == 0
    assert '"ask"' in out, command


@pytest.mark.parametrize(
    "command",
    [
        "git reset --hard",
        "git clean -fd",
        "git branch -D feat/x",
        "git stash drop",
        "git stash clear",
        "git reset \\\n  --hard origin/main",
        "git reset --har HEAD~1",
        "git restore .",
        "git restore src/konsultant_ai/config.py",
        "git restore --staged --worktree .",
        "git checkout -- .",
        "git checkout .",
        "git checkout -f main",
        "git switch --discard-changes main",
        "git branch -df x",
        "git branch --delete --force x",
        "bash -c 'git reset --hard'",
        "git checkout HEAD src/konsultant_ai/config.py",
        "git checkout --theirs docs/spec.md",
    ],
)
def test_asks_before_destroying_uncommitted_work(command: str) -> None:
    code, out = decide(command)
    assert code == 0
    decision = cast(dict[str, dict[str, str]], json.loads(out))["hookSpecificOutput"]
    assert "destroys" in decision["permissionDecisionReason"]


@pytest.mark.parametrize(
    "command",
    [
        'cat "$(printf .en)v"',
        "python3 script.py",
        "echo .env | xargs cat",
        "cat {.env,}",
        "GIT_CONFIG_GLOBAL=/tmp/g git commit -m x",
        'cat ".env',
        "find . -name x -exec git push ;",
        "setsid git push",
        "printf 'git push\\n' | sh",
        "bash -c \"$(cat <<'EOF'\ngit push\nEOF\n)\"",
        "git send-pack origin main",
        "curl -X PUT https://api.github.com/repos/o/r/pulls/8/merge",
        "uv run python -c 'from dotenv import dotenv_values; print(dotenv_values())'",
        "for f in {work}/scripts/*.py; do python3 $f; done",
        "uv run --directory {work}/scripts python page.py",
        "cd {work}/scripts; bash -c 'python3 page.py'",
        "uv run --group corpus {work}/scripts/page.py",
        "F={work}/scripts/page.py; uv run $F",
    ],
)
def test_known_misses_listed_in_decision_0005(command: str, work: Path) -> None:
    """Not a wish: the list in the decision record must match what the guard really does."""
    assert decide(command.replace("{work}", str(work))) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        "git push",
        "git push -u origin feat/x",
        "git push --follow-tags origin feat/x",
        "git push -o ci.skip origin feat/x",
        "git -C ../konsultant-ai push origin feat/x",
        "make ci && git push",
        "bash -c 'git push origin feat/x'",
        "timeout 60 git push",
        "gh pr create --draft",
        "gh pr merge 8 --squash --delete-branch",
        "GH_TOKEN=x gh pr merge 8",
        "gh api -X PUT repos/o/r/pulls/8/merge",
        "gh api -X PUT repos/o/r/pulls/123/merge",
        'gh api -X PUT "repos/o/r/pulls/$PR/merge"',
        "gh api -X POST repos/o/r/merges",
        "gh api repos/o/r/pulls -f title=x -f head=feat/x -f base=main",
        "gh api --method PUT repos/o/r/contents/README.md -f content=x",
        "gh api --input ref.json repos/o/r/git/refs",
        "gh api -XPATCH repos/o/r/git/refs/heads/main -f sha=x",
        "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
        "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input: {}) { x } }'",
        "gh api graphql -f query='mutation { createPullRequest(input: {}) { x } }'",
        "gh api graphql -f query='mutation { createCommitOnBranch(input: {}) { x } }'",
        "gh api -iX PUT repos/o/r/pulls/8/merge",
        'gh api -X "$M" repos/o/r/pulls/8/merge',
        "gh api -X PUT repos/o/r/pulls/8/update-branch",
        "gh api -X POST repos/o/r/merge-upstream -f branch=main",
        "gh api gists --input gist.json",
        "gh pr update-branch 8",
        "gh pr revert 8",
        "gh repo sync o/r",
        "gh gist create a.txt",
        "gh release create v1 --generate-notes",
        "gh release upload v1 a.txt",
        "gh -R o/r pr merge 8",
        "gh pr -R o/r merge 8",
        "gh pr --repo=o/r merge 8",
        "gh pr new --fill",
        "gh repo create x --public --source . --push",
        "env -u GITHUB_TOKEN gh pr create",
        "sudo -u x gh pr merge 8",
        "xargs -I {} gh pr merge {}",
        "bash -euo pipefail -c 'git push'",
        "git subtree push --prefix docs origin pages",
    ],
)
def test_only_the_owner_confirms_what_goes_to_github(command: str) -> None:
    code, out = decide(command)
    assert code == 0
    decision = cast(dict[str, dict[str, str]], json.loads(out))["hookSpecificOutput"]
    assert decision["permissionDecision"] == "ask"
    assert "only the owner confirms" in decision["permissionDecisionReason"]


@pytest.mark.parametrize(
    "command",
    [
        "gh pr view 8",
        "gh pr -R o/r checks 8",
        "gh api repos/o/r/pulls/8",
        "gh api repos/o/r/pulls",
        "gh api -X GET repos/o/r/pulls -f state=open",
        "gh api -X get repos/o/r/pulls -f state=open",
        "gh api -iX GET repos/o/r/pulls",
        "gh gist view 1",
        "gh release view v1",
        "gh api graphql -f query='query { repository { pullRequest(number: 8) { title } } }'",
        "gh api repos/o/r/contents/README.md",
        "gh api -X PATCH repos/o/r/pulls/8 -F body=@body.md",
        "gh api -X POST repos/o/r/issues/8/labels -f 'labels[]=gate'",
        "git subtree split --prefix docs",
    ],
)
def test_reading_github_and_the_text_of_a_pull_request_pass(command: str) -> None:
    assert decide(command) == (0, "")


@pytest.mark.parametrize("code", ["git add -A", "git push --force"])
def test_a_shell_with_joined_options_is_read_too(code: str) -> None:
    assert decide(f"bash -euo pipefail -c '{code}'")[0] == 2


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """A folder of scripts, one of them with the name of a module of Python."""
    names = ("scripts/code.py", "scripts/page.py", "email/__init__.py", "plugin/repeat.py")
    for name in (*names, "plugin/build.py"):  # a package, a known miss of decision 0005
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "command",
    [
        "PYTHONPATH={work}/scripts uv run pytest -p again tests/unit",
        "P={work}/scripts; cd /tmp\n(PYTHONPATH=$P uv run --no-sync pytest) & wait",
        'W={work} && PYTHONPATH="src:${{W}}/scripts" python -m pytest',
        "export PYTHONPATH={work}/scripts; pytest",
        "env PYTHONPATH={work}/scripts pytest",
        "cd {work} && PYTHONPATH=$PWD/scripts pytest",
        "PYTHONPATH={work} pytest",
        "python3 {work}/scripts/page.py",
        "uv run python -B {work}/scripts/page.py",
        "cd {work}/scripts && python3 page.py",
        "uv run --no-sync {work}/scripts/page.py",
        "{work}/scripts/page.py",
        "F={work}/scripts/page.py; python3 $F",
        "python3 -X dev {work}/scripts/page.py",
        "python3 -Werror -u {work}/scripts/page.py",
        "cd {work}/scripts && python3 -c 'import page'",
        "cd {work}/scripts && python3 -m page",
        "cd {work}/scripts && python3 - < page.py",
    ],
)
def test_a_script_cannot_take_the_place_of_a_module_of_python(command: str, work: Path) -> None:
    code, reason = decide(command.format(work=work))
    assert code == 2, command
    assert "code.py" in reason or "email" in reason


@pytest.mark.parametrize(
    "command",
    [
        "PYTHONPATH={work}/plugin uv run pytest -p repeat tests/unit",
        "PYTHONPATH=src:. uv run pytest",
        "PYTHONPATH={work}/not-there:$NOT_SET pytest",
        "python3 {work}/plugin/repeat.py {work}/scripts/page.py",
        "python3 -I {work}/scripts/page.py",
        "PYTHONPATH={work}/scripts python3 -I {work}/scripts/page.py",
        "python3 -m pytest {work}/scripts/page.py",
        "python3 -P {work}/scripts/page.py",
        "cd {work}/scripts && python3 -Ic 'import page'",
        "cd {work}/plugin && python3 -X importtime repeat.py",
        "ls {work}/scripts; cat {work}/scripts/page.py",
    ],
)
def test_other_folders_and_an_isolated_python_pass(command: str, work: Path) -> None:
    assert decide(command.format(work=work)) == (0, ""), command


def test_a_refusal_wins_over_an_ask() -> None:
    code, _ = decide("runpodctl pod start x && git push -f")
    assert code == 2


@pytest.mark.parametrize("stdin", ["", "not json", '{"tool_input": {}}', '{"tool_input": 3}'])
def test_unexpected_input_passes(stdin: str) -> None:
    run = guard(stdin)
    assert run.returncode == 0


def payload(command: str) -> str:
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})


def test_a_refusal_reaches_claude_code_with_its_reason() -> None:
    run = guard(payload("git add -A"))
    assert run.returncode == 2
    assert "name the files" in run.stderr


def test_a_question_reaches_claude_code_in_the_shape_it_reads() -> None:
    # Exit 0 without this output means "allowed": the user would never be asked.
    run = guard(payload("git reset --hard"))
    assert run.returncode == 0
    answer = cast(dict[str, dict[str, str]], json.loads(run.stdout))["hookSpecificOutput"]
    assert (answer["hookEventName"], answer["permissionDecision"]) == ("PreToolUse", "ask")
    assert "destroys" in answer["permissionDecisionReason"]


def test_every_shell_wrapper_and_keyword_is_seen_through() -> None:
    shells = ["sh", "bash", "zsh", "dash", "ksh"]
    wrappers = ["env", "command", "exec", "nohup", "time", "builtin", "nice", "sudo", "xargs"]
    wrappers += ["stdbuf", "caffeinate"]
    keywords = ["{", "!", "if", "then", "else", "elif", "do", "while", "until"]
    commands = [f"{shell} -c 'git push -f'" for shell in shells]
    commands += [f"{word} git push -f" for word in [*wrappers, *keywords]]
    assert [command for command in commands if decide(command)[0] != 2] == []


def test_an_escaped_quote_does_not_end_the_quoted_text() -> None:
    assert decide('git commit -m "say \\"cat .env\\" aloud"') == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "fix # 2" && git push -f',
        r'echo "a \" # b" && git push -f',
        'echo "it\'s $(git push -f)"',
        r"echo \' $(git push -f)",
        r"""echo "\"' $(git push -f)\"""",
    ],
)
def test_text_in_quotes_does_not_hide_the_command_after_it(command: str) -> None:
    """A `#` in quotes starts no comment; an apostrophe in double quotes makes nothing literal."""
    assert decide(command)[0] == 2
