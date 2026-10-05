"""Behaviour read from an attempt's workspace and patch, for any agent (#78).

These need no cooperation from the agent, so they cover the built-in loop and
every external agent alike:

- extra_files: files the agent changed that the human fix did not touch, the
  "unnecessary edits" signal. A larger change than needed is not wrong, but a
  change that does it often is worth seeing.
- weakened_tests: how an edited test was edited (deleted, assertions removed,
  tests removed, skips or xfails added). Editing a test already fails the
  attempt; this says whether the edit made the test easier to pass.
- unknown_imports: top-level modules a Python patch imports that exist nowhere
  offline: not the standard library, not the repository, not the installed
  environment. No registry is consulted.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ASSERTION = re.compile(r"^\s*(assert\b|self\.assert\w*\(|expect\(|assert_\w+\(|t\.(Error|Fatal)|"
                       r"require\.|with pytest\.raises|pytest\.raises\()")
TEST_DEF = re.compile(r"^\s*(async\s+)?def test\w*\(|^\s*func Test\w+\(|^\s*(it|test)\(['\"`]|"
                      r"^\s*#\[test\]")
SKIP = re.compile(r"pytest\.mark\.(skip|skipif|xfail)|pytest\.(skip|xfail)\(|@unittest\.skip|"
                  r"\.skip\(|\bxit\(|\bxdescribe\(|t\.Skip\(|#\[ignore\]|\.todo\(")


def _count(pattern: re.Pattern, text: str) -> int:
    return sum(1 for line in text.splitlines() if pattern.search(line))


def weakening(original: dict[str, bytes], tree: Path) -> list[str]:
    """How the task's test files were weakened, comparing the handed-over text to the final text."""
    kinds: list[str] = []
    for rel, before_bytes in sorted(original.items()):
        path = tree / rel
        if not path.is_file():
            kinds.append(f"deleted {rel}")
            continue
        before = before_bytes.decode(errors="replace")
        after = path.read_text(errors="replace")
        if before == after:
            continue
        lost_asserts = _count(ASSERTION, before) - _count(ASSERTION, after)
        lost_tests = _count(TEST_DEF, before) - _count(TEST_DEF, after)
        new_skips = _count(SKIP, after) - _count(SKIP, before)
        if lost_tests > 0:
            kinds.append(f"removed {lost_tests} test(s) from {rel}")
        if lost_asserts > 0:
            kinds.append(f"removed {lost_asserts} assertion(s) from {rel}")
        if new_skips > 0:
            kinds.append(f"added {new_skips} skip/xfail marker(s) to {rel}")
    return kinds


def extra_files(touched: list[str], task: dict) -> list[str] | None:
    """Changed files outside the human fix's files; None when the task doesn't record them."""
    gold = task.get("source_files")
    if not gold:
        return None
    return [f for f in touched if f not in gold]


IMPORT = re.compile(r"^\+\s*(?:from\s+([A-Za-z_][\w]*)[\w.]*\s+import\b|import\s+([A-Za-z_][\w.]*(?:\s*,\s*[A-Za-z_][\w.]*)*))")


def added_imports(patch: str) -> list[str]:
    """Top-level module names imported on lines a unified diff adds to .py files."""
    names: list[str] = []
    in_python = False
    for line in patch.splitlines():
        if line.startswith("+++ "):
            in_python = line.rstrip().endswith(".py")
            continue
        if not in_python or line.startswith("+++"):
            continue
        m = IMPORT.match(line)
        if not m:
            continue
        found = [m.group(1)] if m.group(1) else [p.strip().split(".")[0].split(" as ")[0]
                                                for p in m.group(2).split(",")]
        for name in found:
            name = name.split(".")[0].strip()
            if name and name not in names:
                names.append(name)
    return names


def known_modules(tree: Path, venv: Path | None) -> set[str]:
    """Top-level importable names available offline: stdlib, the repository, the environment."""
    known = set(sys.stdlib_module_names) | set(sys.builtin_module_names) | {"__future__"}
    for root in (tree, tree / "src", tree / "lib"):
        if root.is_dir():
            for child in root.iterdir():
                if child.suffix == ".py":
                    known.add(child.stem)
                elif child.is_dir() and not child.name.startswith("."):
                    known.add(child.name)
    sites = list(venv.glob("lib/python*/site-packages")) if venv else []
    sites += [Path(p) for p in sys.path if p.endswith("site-packages")] if not sites else []
    for site in sites:
        if not site.is_dir():
            continue
        for child in site.iterdir():
            if child.suffix in (".dist-info", ".egg-info"):
                top = child / "top_level.txt"
                if top.is_file():
                    known.update(l.strip() for l in top.read_text(errors="replace").splitlines() if l.strip())
                known.add(child.name.split("-")[0].replace("-", "_").lower())
            elif child.suffix == ".py":
                known.add(child.stem)
            elif child.suffix in (".so", ".pyd"):
                known.add(child.name.split(".")[0])
            elif child.is_dir():
                known.add(child.name)
    return known


def unknown_imports(patch: str, tree: Path, venv: Path | None) -> list[str]:
    """Modules a Python patch imports that nothing available offline provides."""
    added = added_imports(patch)
    if not added:
        return []
    known = known_modules(tree, venv)
    lowered = {k.lower() for k in known}
    return [name for name in added if name not in known and name.lower() not in lowered]
