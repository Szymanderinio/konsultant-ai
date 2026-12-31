"""Do the links of the README and of CONTRIBUTING.md work where a visitor clicks them?

GitHub shows both on the first page of the repository and reads their links from the main folder,
wherever the file is. This follows every link and image to this repository on those two tabs. It
needs the network and the state of `main`, so it runs after a merge (`make github-links`) and not in
`make ci`. Stdlib only.
"""

from __future__ import annotations

import html
import re
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPResponse
from typing import cast
from urllib.error import HTTPError
from urllib.request import Request, urlopen

TABS = {"README": "", "contributing": "?tab=contributing-ov-file"}
ARTICLE = re.compile(r'<article class="markdown-body.*?</article>', re.DOTALL)
# A tab can come inside JSON.
ESCAPED = {'\\"': '"', "\\u003c": "<", "\\u003e": ">", "\\u0026": "&"}


def origin() -> str:
    command = ["git", "remote", "get-url", "origin"]
    return name(subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip())


def name(remote: str) -> str:
    return re.split(r"github\.com[:/]", remote)[-1].removesuffix(".git")


def fetch(path: str) -> tuple[int, str]:
    browser = {"User-Agent": "Mozilla/5.0"}
    try:
        with cast(
            HTTPResponse,
            urlopen(Request(f"https://github.com{path}", headers=browser), timeout=30),
        ) as reply:
            return reply.status, reply.read().decode("utf-8", errors="replace")
    except HTTPError as error:
        return error.code, ""


def links(repo: str, page: str) -> list[str]:
    for sign, plain in ESCAPED.items():
        page = page.replace(sign, plain)
    text = html.unescape(" ".join(ARTICLE.findall(page)))
    return sorted(set(re.findall(rf'(?:href|src)="(/{re.escape(repo)}/[^"#]+)', text)))


def problems(repo: str, fetch: Callable[[str], tuple[int, str]]) -> list[str]:
    def status_of(target: str) -> int:
        return fetch(target)[0]

    found: list[str] = []
    for tab, address in TABS.items():
        status, page = fetch(f"/{repo}{address}")
        targets = links(repo, page) if status == 200 else []
        if not targets:
            found.append(f"{tab}: no links read, HTTP {status}")
        with ThreadPoolExecutor(5) as pool:
            answers = pool.map(status_of, targets)
            found += [
                f"{tab}: {status} {target}"
                for target, status in zip(targets, answers, strict=True)
                if status != 200
            ]
    return found


def main() -> int:
    found = problems(origin(), fetch)
    for problem in found:
        print(f"github: {problem}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
