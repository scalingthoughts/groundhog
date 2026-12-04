#!/usr/bin/env python3
"""Check the links in Groundhog's Markdown documentation (#80).

Relative links must point at a file or folder that exists in the repository;
that check is offline and runs in the test suite. With --network, every
http(s) link is also fetched, and GitHub-relative links such as
`../../issues/59` are checked against the repository on github.com.

    python scripts/check_links.py              # relative links only
    python scripts/check_links.py --network    # and external ones
"""

from __future__ import annotations

import argparse
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/scalingthoughts/groundhog"
# Documentation a visitor reads. Study write-ups are records of their time and
# are checked for relative links only.
DOCS = ["README.md", "CONTRIBUTING.md", "SECURITY.md", "AGENTS.md", "docs", "examples",
        "study", "analysis", "groundhog/data/toolsets/README.md"]
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def markdown_files() -> list[Path]:
    out: list[Path] = []
    for entry in DOCS:
        path = ROOT / entry
        if path.is_dir():
            out += sorted(path.rglob("*.md"))
        elif path.exists():
            out.append(path)
    return out


def links(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    # Links inside code blocks are examples, not links.
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    return LINK.findall(text)


def github_relative(path: Path, target: str) -> str | None:
    """`../../issues/59` from the README means the repository's issue 59 on GitHub."""
    m = re.match(r"(?:\.\./)+(issues|pulls|discussions|actions|releases)(.*)", target)
    if m and path.parent == ROOT:
        return f"{REPO_URL}/{m.group(1)}{m.group(2)}"
    return None


def check(network: bool) -> list[str]:
    problems: list[str] = []
    external: dict[str, list[str]] = {}
    for path in markdown_files():
        where = path.relative_to(ROOT)
        for target in links(path):
            if target.startswith(("mailto:", "#")):
                continue
            if target.startswith(("http://", "https://")):
                external.setdefault(target, []).append(str(where))
                continue
            url = github_relative(path, target)
            if url:
                external.setdefault(url, []).append(str(where))
                continue
            file_part = target.split("#", 1)[0]
            if not file_part:
                continue
            resolved = (path.parent / file_part).resolve()
            if not resolved.exists():
                problems.append(f"{where}: {target} does not exist")
    if network:
        for url, sources in sorted(external.items()):
            status = fetch(url)
            if status:
                problems.append(f"{sources[0]}: {url} -> {status}")
    return problems


def fetch(url: str) -> str | None:
    """None when the link works, otherwise what went wrong."""
    if url.startswith(REPO_URL):
        # Issues and pull requests are checked through `gh`, which also works
        # while the repository is private. Other pages on it are skipped.
        import subprocess
        m = re.match(r"/(issues|pull|pulls)/(\d+)$", url[len(REPO_URL):].split("#")[0])
        if not m:
            return None
        done = subprocess.run(["gh", "api", f"repos/scalingthoughts/groundhog/issues/{m.group(2)}",
                               "--silent"], capture_output=True, text=True)
        return None if done.returncode == 0 else (done.stderr.strip()[:80] or "not found")
    request = urllib.request.Request(url, method="GET", headers={"User-Agent": "link-check"})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return None if response.status < 400 else str(response.status)
    except urllib.error.HTTPError as exc:
        # Some sites refuse scripted requests but serve browsers fine.
        return None if exc.code in (403, 429) else str(exc.code)
    except Exception as exc:  # noqa: BLE001 - report, don't crash
        return type(exc).__name__


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--network", action="store_true", help="also fetch external links")
    args = parser.parse_args()
    problems = check(args.network)
    for line in problems:
        print(line)
    print(f"{len(problems)} broken link(s)" if problems else "all links resolve")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
