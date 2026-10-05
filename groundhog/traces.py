"""What an external agent did, from its own event stream (#78).

The built-in loop sees every tool call it dispatches. An external agent's
calls happen inside its own process, so the only record is what the agent
prints. Claude Code with `--output-format stream-json --verbose` prints one
JSON event per line: each tool call as an assistant event, each tool result as
a user event, and a final `result` event with turns, tokens and cost.

Agents without a parser here leave every behaviour field unknown (None), never
zero: "made no tool calls" and "we could not see its tool calls" are different
findings.
"""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import asdict, dataclass, field

# Claude Code's tool names, grouped into the kinds #78 reports.
TOOL_KINDS = {
    "Read": "read", "LS": "read", "NotebookRead": "read",
    "Glob": "search", "Grep": "search",
    "Edit": "edit", "MultiEdit": "edit", "Write": "edit", "NotebookEdit": "edit",
    "Bash": "shell", "BashOutput": "shell", "KillShell": "shell",
    "WebFetch": "web", "WebSearch": "web",
    "Task": "agent", "TodoWrite": "plan",
}
EDIT_TOOLS = {name for name, kind in TOOL_KINDS.items() if kind == "edit"}

TEST_COMMAND = re.compile(
    r"\b(pytest|py\.test|python[0-9.]* -m (pytest|unittest)|tox|nox|go test|cargo test|"
    r"npm (run )?test|npx (vitest|jest)|yarn test|pnpm test|vitest|jest|make test)\b")
INSTALL = re.compile(
    r"\b(?:pip3?|python[0-9.]* -m pip|uv pip)\s+install\s+(?P<pip>.+)"
    r"|\buv add\s+(?P<uv>.+)|\bpoetry add\s+(?P<poetry>.+)"
    r"|\b(?:npm|pnpm|yarn)\s+(?:i|install|add)\s+(?P<npm>.+)|\bcargo add\s+(?P<cargo>.+)")


@dataclass
class AgentTrace:
    tool_calls: int = 0
    by_kind: dict[str, int] = field(default_factory=dict)
    by_name: dict[str, int] = field(default_factory=dict)
    tool_errors: int = 0
    turns: int | None = None              # model turns, from the result event when it arrived
    first_edit_call: int | None = None    # 1-based index of the first edit among tool calls
    test_runs: int = 0                    # shell commands that run tests
    repeated_commands: int = 0            # shell commands run again verbatim (retries)
    installs: list[str] = field(default_factory=list)  # packages the agent asked a package manager for
    finished: bool = False                # the result event arrived (False when killed by the timeout)
    # Tokens per model, from each assistant message's usage, counting each message once (#83).
    # Input and cache counts are exact; output counts in the stream are a snapshot taken as the
    # message starts, so a cost built from them is a lower bound.
    token_usage: dict[str, dict[str, int]] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


def _events(stdout: str):
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event


def installed_packages(command: str) -> list[str]:
    """Package names a shell command asks a package manager to install."""
    names: list[str] = []
    for part in re.split(r"&&|\|\||;|\|", command):
        m = INSTALL.search(part)
        if not m:
            continue
        rest = next(v for v in m.groupdict().values() if v)
        try:
            words = shlex.split(rest)
        except ValueError:
            words = rest.split()
        skip = False
        for w in words:
            if skip:
                skip = False
                continue
            if w in ("-r", "--requirement", "-c", "--constraint", "-e", "--editable", "-i", "--index-url",
                     "--extra-index-url", "-f", "--find-links", "--target", "-t"):
                skip = True
                continue
            if w.startswith("-") or w in (".", "..") or "/" in w or w.endswith((".txt", ".whl", ".tar.gz")):
                continue
            name = re.split(r"[<>=!~\[;@ ]", w, maxsplit=1)[0]
            if name and name not in names:
                names.append(name)
    return names


def parse_trace(stdout: str) -> AgentTrace | None:
    """Behaviour from a Claude Code stream-json transcript, or None if stdout isn't one."""
    trace = AgentTrace()
    seen_stream = False
    commands: dict[str, int] = {}
    messages: dict[str, tuple[str, dict]] = {}  # message id -> (model, its latest usage)
    for event in _events(stdout):
        kind = event.get("type")
        if kind == "system" and event.get("subtype") == "init":
            seen_stream = True
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        content = message.get("content") if isinstance(message.get("content"), list) else []
        if kind == "assistant":
            seen_stream = True
            if isinstance(message.get("usage"), dict):
                key = message.get("id") or f"anon-{len(messages)}"
                messages[key] = (str(message.get("model") or "unknown"), message["usage"])
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                name = str(block.get("name", "?"))
                trace.tool_calls += 1
                trace.by_name[name] = trace.by_name.get(name, 0) + 1
                k = TOOL_KINDS.get(name, "mcp" if name.startswith("mcp__") else "other")
                trace.by_kind[k] = trace.by_kind.get(k, 0) + 1
                if name in EDIT_TOOLS and trace.first_edit_call is None:
                    trace.first_edit_call = trace.tool_calls
                command = (block.get("input") or {}).get("command") if name == "Bash" else None
                if isinstance(command, str):
                    norm = " ".join(command.split())
                    commands[norm] = commands.get(norm, 0) + 1
                    if TEST_COMMAND.search(norm):
                        trace.test_runs += 1
                    for pkg in installed_packages(norm):
                        if pkg not in trace.installs:
                            trace.installs.append(pkg)
        elif kind == "user":
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result" and block.get("is_error"):
                    trace.tool_errors += 1
        elif kind == "result":
            # Not evidence of a stream: --output-format json prints only this event,
            # and "no tool events" there means unseen, not none.
            trace.finished = True
            if isinstance(event.get("num_turns"), int):
                trace.turns = event["num_turns"]
    if not seen_stream:
        return None
    trace.repeated_commands = sum(n - 1 for n in commands.values() if n > 1)
    for model, u in messages.values():
        t = trace.token_usage.setdefault(model, {"input": 0, "cache_write_1h": 0, "cache_write_5m": 0,
                                                 "cache_read": 0, "output": 0})
        written = int(u.get("cache_creation_input_tokens") or 0)
        split = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
        five = int(split.get("ephemeral_5m_input_tokens") or 0)
        t["input"] += int(u.get("input_tokens") or 0)
        t["cache_write_5m"] += five
        # Claude Code writes to the one-hour cache; without a split, count writes there.
        t["cache_write_1h"] += written - five
        t["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
        t["output"] += int(u.get("output_tokens") or 0)
    return trace


def partial_cost(trace: AgentTrace) -> float | None:
    """A lower bound on what a killed agent spent, from its streamed token counts (#83).

    Priced at list rates (models.py): cache writes at 2x input for the one-hour
    cache and 1.25x for the five-minute one, cache reads at 0.1x. None when a
    model has no price, or nothing was streamed.
    """
    if not trace.token_usage:
        return None
    from .models import load_pricing
    prices = load_pricing()
    total = 0.0
    for model, t in trace.token_usage.items():
        price = next(((i, o) for name, (i, o) in prices.items() if name in model), None)
        if price is None:
            return None
        per_in, per_out = price[0] / 1e6, price[1] / 1e6
        total += (t["input"] + 2.0 * t["cache_write_1h"] + 1.25 * t["cache_write_5m"]
                  + 0.1 * t["cache_read"]) * per_in + t["output"] * per_out
    return total
