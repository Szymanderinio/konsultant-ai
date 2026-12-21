"""Capture the README images from the running system: `make up`, then `make readme-media`.

Calls the real app (its lifespan, real clients, the compose services) and the real Bash hook, and
saves what a terminal would show as SVG in docs/readme/. Readiness is captured twice: with every
service up, and with Redis stopped (restarted before the script ends). Nothing is drawn by hand.
"""

from __future__ import annotations

import asyncio
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import cast

import httpx
from rich.console import Console
from rich.json import JSON

from konsultant_ai.api.app import create_app
from konsultant_ai.config import Settings

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "readme"
WIDTH = 100


async def ready() -> httpx.Response:
    app = create_app(Settings())
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client,
    ):
        return await client.get("/health/ready")


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, capture_output=True)


def recorder() -> Console:
    """A console that only records: the SVG is the output, not the terminal."""
    return Console(record=True, width=WIDTH, force_terminal=True, file=io.StringIO())


def show(console: Console, label: str, resp: httpx.Response) -> None:
    console.print(f"[bold]GET /health/ready[/]  [dim]# {label}[/]", highlight=False)
    console.print(f"HTTP {resp.status_code}  cache-control: {resp.headers['cache-control']}")
    report = cast(dict[str, object], json.loads(resp.text))
    console.print(f'{{"status": "{report["status"]}", "probes": [')
    probes = cast(list[dict[str, object]], report["probes"])
    for i, probe in enumerate(probes):
        console.print("  ", JSON.from_data(probe, indent=None), "," * (i < len(probes) - 1), sep="")
    console.print("]}")
    console.print()


def capture_health() -> None:
    console = recorder()
    show(console, "the app with its real clients; Qdrant, Redis, Postgres up", asyncio.run(ready()))
    compose("stop", "redis")
    try:
        show(console, "after docker compose stop redis", asyncio.run(ready()))
    finally:
        compose("up", "-d", "--wait", "redis")
    console.save_svg(str(OUT / "health.svg"), title="konsultant-ai: readiness")


def capture_guard() -> None:
    console = recorder()
    for command in [
        "timeout 60 git push --force origin main",
        "bash -lc 'cat .env'",
        "git add -A",
        "git commit -m 'fix(guard): handle (parens)' -- tools/hooks/bash_guard.py",
    ]:
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
        run = subprocess.run(
            [sys.executable, "-I", str(ROOT / "tools" / "hooks" / "bash_guard.py")],
            input=payload,
            capture_output=True,
            text=True,
            check=False,
        )
        verdict = "[red]refused[/]" if run.returncode == 2 else "[green]allowed[/]"
        console.print(f"[bold]agent:[/] {command}", markup=True, highlight=False)
        reason = run.stderr.strip().removeprefix("Blocked by tools/hooks/bash_guard.py: ")
        detail = f": {reason}" if reason else ""
        console.print(f"  {verdict}, exit {run.returncode}{detail}", highlight=False)
        console.print()
    console.save_svg(str(OUT / "guard.svg"), title="konsultant-ai: the Bash hook")


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    capture_health()
    capture_guard()
    print(f"wrote {OUT / 'health.svg'} and {OUT / 'guard.svg'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
