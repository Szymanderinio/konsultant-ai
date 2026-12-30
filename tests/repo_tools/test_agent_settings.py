"""`.claude/settings.json`: the hook it runs exists; the `.env` read rules are ordered right."""

import json
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = cast(dict[str, object], json.loads((ROOT / ".claude" / "settings.json").read_text()))


def test_the_bash_hook_points_at_the_guard() -> None:
    hooks = cast(dict[str, list[dict[str, list[dict[str, str]]]]], SETTINGS["hooks"])
    commands = [h["command"] for entry in hooks["PreToolUse"] for h in entry["hooks"]]
    assert commands == ['python3 -I "$CLAUDE_PROJECT_DIR/tools/hooks/bash_guard.py"']
    assert (ROOT / "tools" / "hooks" / "bash_guard.py").is_file()


def test_a_push_is_asked_about_in_every_mode() -> None:
    """An ask rule stops for the user also when permission prompts are bypassed."""
    ask = cast(dict[str, list[str]], SETTINGS["permissions"])["ask"]
    assert ask == ["Bash(git push*)", "Bash(gh pr create*)", "Bash(gh pr merge*)"]


def test_env_reads_are_denied_at_any_depth_except_the_example() -> None:
    deny = cast(dict[str, list[str]], SETTINGS["permissions"])["deny"]
    # A `!` negation only carves out of rules listed before it (Claude Code permissions docs).
    assert deny.index("Read(.env)") < deny.index("Read(!.env.example)")
    assert deny.index("Read(.env.*)") < deny.index("Read(!.env.example)")
