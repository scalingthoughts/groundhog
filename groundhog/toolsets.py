"""How the built-in loop's tools are presented to the model (#84).

The loop has four actions: list a directory, read a file, write a file, run
the task's tests. A toolset decides only how they look: each tool's name, its
description, its parameter names, and extra tools that alias an action or
answer with an error. Dispatch maps whatever the model calls back to the
canonical action, so an attempt does the same thing under every toolset and
only the presentation changes. That is what makes a naming ablation measure
naming.

A toolset is a JSON (or, on Python 3.11+, TOML) file:

    {
      "name": "opaque",
      "notes": "why this set exists, and anything it can't make equivalent",
      "tools": [
        {"name": "tool_a", "description": "...", "action": "list_files",
         "params": {"path": {"name": "p", "description": "..."}}},
        {"name": "editor", "description": "...",
         "dispatch": {"param": "command", "description": "...",
                      "values": {"view": "view", "create": "write_file"}},
         "params": {"path": {"name": "path"}, "content": {"name": "file_text"}}},
        {"name": "bash", "description": "...", "error": "bash is not available here"}
      ]
    }

`action` is one of list_files, read_file, write_file, run_tests, or view
(a directory lists, a file reads, as in Anthropic's editor tool). A tool with
`dispatch` picks its action from one argument's value. A tool with `error`
does nothing and returns that error: a decoy for misleading-name conditions.
Every action must stay reachable, or the toolset would take a capability
away instead of renaming it. Presets live in groundhog/data/toolsets/.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

PRESETS = Path(__file__).parent / "data" / "toolsets"

# Each action's parameters, and which are required.
ACTIONS: dict[str, dict[str, bool]] = {
    "list_files": {"path": False},
    "read_file": {"path": True},
    "write_file": {"path": True, "content": True},
    "run_tests": {},
    "view": {"path": True},
}
# Covered by "view" when a toolset uses it instead.
REACHABLE = ("list_files", "read_file", "write_file", "run_tests")


class ToolsetError(ValueError):
    """A toolset file that can't be used as written."""


@dataclass(frozen=True)
class Toolset:
    name: str
    spec: dict
    hash: str

    # --- loading ----------------------------------------------------------------

    @classmethod
    def load(cls, where: str | Path | None) -> "Toolset":
        """A preset by name, a file by path, or the default set for None."""
        if where is None:
            where = "default"
        path = Path(where)
        if not path.exists():
            preset = PRESETS / f"{where}.json"
            if not preset.exists():
                known = ", ".join(sorted(p.stem for p in PRESETS.glob("*.json")))
                raise ToolsetError(f"no toolset file {where!r} and no preset by that name (presets: {known})")
            path = preset
        text = path.read_text()
        if path.suffix == ".toml":
            try:
                import tomllib
            except ModuleNotFoundError as exc:  # Python 3.10
                raise ToolsetError("TOML toolsets need Python 3.11+; use JSON") from exc
            spec = tomllib.loads(text)
        else:
            try:
                spec = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ToolsetError(f"{path}: {exc}") from exc
        return cls.from_spec(spec, default_name=path.stem)

    @classmethod
    def from_spec(cls, spec: dict, default_name: str = "custom") -> "Toolset":
        spec = dict(spec)
        spec.setdefault("name", default_name)
        validate(spec)
        canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"))
        return cls(spec["name"], spec, hashlib.sha256(canonical.encode()).hexdigest()[:12])

    # --- what the model sees -------------------------------------------------------

    @property
    def names(self) -> set[str]:
        return {t["name"] for t in self.spec["tools"]}

    def schema(self) -> list[dict]:
        """Tools as the providers take them: name, description (may be empty), JSON schema."""
        out = []
        for tool in self.spec["tools"]:
            props: dict[str, dict] = {}
            required: list[str] = []
            if "dispatch" in tool:
                d = tool["dispatch"]
                props[d["param"]] = {"type": "string", "enum": sorted(d["values"])}
                if d.get("description"):
                    props[d["param"]]["description"] = d["description"]
                required.append(d["param"])
            for canon, shown in (tool.get("params") or {}).items():
                props[shown["name"]] = {"type": "string"}
                if shown.get("description"):
                    props[shown["name"]]["description"] = shown["description"]
                if "action" in tool and ACTIONS[tool["action"]].get(canon):
                    required.append(shown["name"])
            if "required" in tool:
                required = list(tool["required"])
            body: dict = {"type": "object", "properties": props}
            if required:
                body["required"] = required
            out.append({"name": tool["name"], "description": tool.get("description", ""), "schema": body})
        return out

    def mention(self, action: str) -> str:
        """How to refer to an action in the prompt and the nudges, in this toolset's words."""
        for tool in self.spec["tools"]:
            if tool.get("action") == action:
                return tool["name"]
        for tool in self.spec["tools"]:
            for value, act in (tool.get("dispatch") or {}).get("values", {}).items():
                if act == action or (action in ("read_file", "list_files") and act == "view"):
                    return f"{tool['name']} with {tool['dispatch']['param']} {value}"
        for tool in self.spec["tools"]:
            if action in ("read_file", "list_files") and tool.get("action") == "view":
                return tool["name"]
        return action

    # --- dispatch ----------------------------------------------------------------

    def translate(self, name: str, args: dict) -> tuple[str | None, dict, str | None]:
        """(canonical action, canonical arguments, error) for one call as the model made it.

        Arguments under names the toolset doesn't present are dropped, so a
        model that falls back on the default names gets the same "missing
        argument" feedback whatever the set.
        """
        tool = next((t for t in self.spec["tools"] if t["name"] == name), None)
        if tool is None:
            return None, {}, f"error: unknown tool {name}"
        if "error" in tool:
            return None, {}, f"error: {tool['error']}"
        if "dispatch" in tool:
            d = tool["dispatch"]
            value = args.get(d["param"])
            if not isinstance(value, str) or value not in d["values"]:
                choices = ", ".join(sorted(d["values"]))
                return None, {}, f"error: {d['param']} must be one of {choices}, got {value!r}"
            action = d["values"][value]
        else:
            action = tool["action"]
        params = tool.get("params") or {}
        canonical = {canon: args[shown["name"]] for canon, shown in params.items()
                     if canon in ACTIONS[action] and shown["name"] in args}
        return action, canonical, None


def validate(spec: dict) -> None:
    tools = spec.get("tools")
    if not isinstance(tools, list) or not tools:
        raise ToolsetError("a toolset needs a non-empty 'tools' list")
    seen: set[str] = set()
    reach: set[str] = set()
    for tool in tools:
        name = tool.get("name")
        if not name or not isinstance(name, str):
            raise ToolsetError(f"every tool needs a name: {tool}")
        if name in seen:
            raise ToolsetError(f"two tools are called {name!r}")
        seen.add(name)
        kinds = [k for k in ("action", "dispatch", "error") if k in tool]
        if len(kinds) != 1:
            raise ToolsetError(f"{name}: give exactly one of action, dispatch or error")
        actions: list[str] = []
        if "action" in tool:
            actions = [tool["action"]]
        elif "dispatch" in tool:
            d = tool["dispatch"]
            if not d.get("param") or not d.get("values"):
                raise ToolsetError(f"{name}: dispatch needs 'param' and 'values'")
            actions = list(d["values"].values())
        for action in actions:
            if action not in ACTIONS:
                raise ToolsetError(f"{name}: unknown action {action!r}; one of {', '.join(ACTIONS)}")
        for canon, shown in (tool.get("params") or {}).items():
            if not any(canon in ACTIONS[a] for a in actions):
                raise ToolsetError(f"{name}: parameter {canon!r} belongs to none of its actions")
            if not isinstance(shown, dict) or not shown.get("name"):
                raise ToolsetError(f"{name}: parameter {canon!r} needs a presented 'name'")
        for action in actions:
            for canon, required in ACTIONS[action].items():
                if required and canon not in (tool.get("params") or {}):
                    raise ToolsetError(f"{name}: {action} needs its {canon!r} parameter presented")
            reach.add(action)
            if action == "view":
                reach.update(("list_files", "read_file"))
    missing = [a for a in REACHABLE if a not in reach]
    if missing:
        raise ToolsetError(f"no tool reaches {', '.join(missing)}; a toolset renames actions, it can't remove them")
