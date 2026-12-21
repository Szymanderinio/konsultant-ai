"""The hooks run under whatever `python3` is first on PATH, not the project's Python.

`.githooks/*` and `.claude/settings.json` call `python3 -I`; on macOS that can be the system
Python 3.9. A syntax error there makes Claude Code treat the hook as failed and let the command
through, so the hook scripts keep to Python 3.9 syntax and the standard library.
"""

import ast
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HOOK_SCRIPTS = sorted([*ROOT.glob("tools/hooks/*.py"), *ROOT.glob("tools/git_hooks/*.py")])
SYSTEM_PYTHON = Path("/usr/bin/python3")


@pytest.mark.parametrize("script", HOOK_SCRIPTS, ids=[p.name for p in HOOK_SCRIPTS])
def test_hook_script_parses_as_python_3_9(script: Path) -> None:
    ast.parse(script.read_text(encoding="utf-8"), filename=str(script), feature_version=(3, 9))


@pytest.mark.skipif(not SYSTEM_PYTHON.exists(), reason="no system Python at /usr/bin/python3")
def test_the_bash_guard_refuses_under_the_system_python() -> None:
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git add -A"}})
    run = subprocess.run(
        [str(SYSTEM_PYTHON), "-I", str(ROOT / "tools" / "hooks" / "bash_guard.py")],
        input=payload,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 2, run.stderr
