#!/usr/bin/env python3
"""Write docs/commands.md from each command's own --help.

The reference is generated, not written, so it can't drift from the code.
Re-run after changing any command's flags:

    python scripts/gen_command_docs.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ["bench", "ab", "mine", "validate", "run", "compare", "report", "show",
            "packs", "export", "badge", "doctor", "demo"]

INTRO = """# Command reference

Generated from each command's `--help` by `scripts/gen_command_docs.py`;
don't edit by hand. For what to run when, start with the
[README](../README.md); for how the commands fit together, see
[how-it-works.md](how-it-works.md).

`groundhog --help` lists the commands, and `groundhog --version` prints the
version to report with any result.

| command | what it does |
|---|---|
"""


def helptext(*args: str) -> str:
    env = {**os.environ, "COLUMNS": "100", "NO_COLOR": "1"}
    done = subprocess.run([sys.executable, "-m", "groundhog", *args], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    return (done.stdout or done.stderr).rstrip()


def main() -> None:
    overview = helptext("--help")
    table = []
    for line in overview.splitlines():
        parts = line.split()
        if len(parts) > 2 and parts[0] == "groundhog" and parts[1] in COMMANDS:
            words = line.split(None, 2)[2]
            # "<repo>   what it does" -> drop the argument placeholder.
            while words.startswith("<"):
                words = words.split(None, 1)[1] if " " in words else ""
            table.append(f"| [`{parts[1]}`](#groundhog-{parts[1]}) | {words.strip()} |")
    sections = [INTRO + "\n".join(table) + "\n"]
    for command in COMMANDS:
        sections.append(f"## groundhog {command}\n\n```\n{helptext(command, '--help')}\n```\n")
    (ROOT / "docs" / "commands.md").write_text("\n".join(sections))
    print(f"wrote docs/commands.md ({len(COMMANDS)} commands)")


if __name__ == "__main__":
    main()
