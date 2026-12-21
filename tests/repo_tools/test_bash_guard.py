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

GUARD = Path(__file__).resolve().parents[2] / "tools" / "hooks" / "bash_guard.py"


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
        "git push origin feat/health",
        "git log --oneline -5 -- .env.example",
        "cat .env.example",
        "cp .env.example .env",
        "uv run pytest -m integration",
        "grep -rn add_argument tools/",
        "echo 'git add -A is refused'",
        "docker compose up -d --wait",
    ],
)
def test_allows(command: str) -> None:
    assert decide(command) == (0, "")


def test_asks_before_paid_gpu_time() -> None:
    code, out = decide("runpodctl create pod --gpuType 'RTX 5090'")
    assert code == 0
    decision = cast(dict[str, dict[str, str]], json.loads(out))["hookSpecificOutput"]
    assert decision["permissionDecision"] == "ask"
    assert "paid GPU" in decision["permissionDecisionReason"]


def test_a_refusal_wins_over_an_ask() -> None:
    code, _ = decide("runpodctl start pod x && git push -f")
    assert code == 2


@pytest.mark.parametrize("stdin", ["", "not json", '{"tool_input": {}}', '{"tool_input": 3}'])
def test_unexpected_input_passes(stdin: str) -> None:
    run = guard(stdin)
    assert run.returncode == 0


def test_hook_protocol_end_to_end() -> None:
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git add -A"}})
    run = subprocess.run(
        [sys.executable, "-I", str(GUARD)],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 2
    assert "name the files" in run.stderr
