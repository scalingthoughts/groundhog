"""Behaviour as secondary outcomes in ab and compare (#78).

Solve rate is the answer. These say how the agent got there: tool calls,
test runs, retries, test edits, unnecessary edits, unknown imports, installs.
On a few dozen tasks most differences in them are noise, so:

- every measure is paired over tasks, with a 95% interval;
- p-values are Holm-corrected across all the measures shown;
- a measure is flagged only when its corrected p is below 0.05 *and* its
  interval excludes zero, and none of them ever becomes the headline verdict;
- with fewer than MIN_TASKS tasks measured on both sides, it says so instead
  of showing a direction.

Unknown values (an agent that doesn't stream its events) are skipped, never
counted as zero.
"""

from __future__ import annotations

from .stats import holm, paired_values

MIN_TASKS = 10


def _trace(key):
    return lambda r: (r.get("trace") or {}).get(key) if r.get("trace") else None


def _tool_calls(r):
    if r.get("trace"):
        return r["trace"].get("tool_calls")
    calls = (r.get("tools") or {}).get("calls")
    return calls if r.get("agent", "builtin") == "builtin" and calls is not None else None


def _turns(r):
    if r.get("trace"):
        return r["trace"].get("turns")
    return r.get("turns") or None if r.get("agent", "builtin") == "builtin" else None


# (key, label, binary, value). Binary measures are shares of attempts; the rest are per-task means.
MEASURES = [
    ("broke_tests", "broke other tests", True, lambda r: (r.get("broke_pass_to_pass") or 0) > 0),
    ("edited_tests", "edited a test", True, lambda r: bool(r.get("tampered_with_tests"))),
    ("weakened_tests", "weakened a test", True, lambda r: bool(r.get("weakened_tests"))),
    ("extra_files", "changed files the fix didn't", True,
     lambda r: None if r.get("extra_files") is None else bool(r["extra_files"])),
    ("unknown_imports", "imported unknown modules", True,
     lambda r: None if r.get("unknown_imports") is None else bool(r["unknown_imports"])),
    ("installs", "installed packages", True,
     lambda r: None if not r.get("trace") else bool(r["trace"].get("installs"))),
    ("retried", "re-ran a command", True,
     lambda r: None if not r.get("trace") else (r["trace"].get("repeated_commands") or 0) > 0),
    ("tool_calls", "tool calls", False, _tool_calls),
    ("test_runs", "test runs", False, _trace("test_runs")),
    ("turns", "turns", False, _turns),
    ("files_touched", "files touched", False, lambda r: len(r.get("files_touched") or [])),
    ("minutes", "minutes", False, lambda r: (r.get("seconds") or 0) / 60),
]


def rows(a: list[dict], b: list[dict]) -> list[dict]:
    """One row per measure with data on both sides: estimate, interval, corrected p, flag."""
    out = []
    for key, label, binary, value in MEASURES:
        pv = paired_values(a, b, value, binary=binary)
        if pv is None:
            continue
        if binary and pv.a_mean == 0 and pv.b_mean == 0:
            continue  # never happened on either side: nothing to say
        out.append({"key": key, "label": label, "binary": binary, "tasks": pv.tasks,
                    "a": pv.a_mean, "b": pv.b_mean, "delta": pv.delta, "low": pv.low, "high": pv.high,
                    "p_value": pv.p_value, "enough": pv.tasks >= MIN_TASKS})
    tested = [r for r in out if r["enough"]]
    for r, adj in zip(tested, holm([r["p_value"] for r in tested])):
        r["p_holm"] = adj
        r["flag"] = adj < 0.05 and (r["low"] > 0 or r["high"] < 0)
    for r in out:
        r.setdefault("p_holm", None)
        r.setdefault("flag", False)
    return out


def _fmt(row: dict, x: float) -> str:
    return f"{x:.0%}" if row["binary"] else f"{x:.1f}"


def _diff(row: dict) -> str:
    if row["binary"]:
        pts = lambda v: f"{v * 100:+.0f}"
        return f"{pts(row['delta'])} pts ({pts(row['low'])} to {pts(row['high'])})"
    return f"{row['delta']:+.1f} ({row['low']:+.1f} to {row['high']:+.1f})"


def table(rs: list[dict], label_a: str, label_b: str) -> list[str]:
    """Lines for compare's BEHAVIOUR (secondary) block."""
    if not rs:
        return ["  No behaviour measures on both sides (external agents need a streamed trace)."]
    tested = sum(1 for r in rs if r["enough"])
    lines = [f"{'':<30}{label_a:>10}{label_b:>10}   {'difference (95% CI)':<28}{'tasks':>6}"]
    for r in rs:
        if not r["enough"]:
            lines.append(f"{r['label']:<30}{'':>20}   {'too few to tell':<28}{r['tasks']:>6}")
            continue
        mark = "  !" if r["flag"] else ""
        lines.append(f"{r['label']:<30}{_fmt(r, r['a']):>10}{_fmt(r, r['b']):>10}   "
                     f"{_diff(r):<28}{r['tasks']:>6}{mark}")
    lines.append(f"  Secondary: solve rate is the verdict. '!' marks a difference whose 95% interval excludes")
    lines.append(f"  zero and whose p stays below 0.05 after Holm correction over {tested} comparison(s).")
    return lines


def verdict_lines(rs: list[dict], label_a: str, label_b: str) -> list[str]:
    """For ab's plain verdict: only what survives correction, never a headline."""
    flagged = [r for r in rs if r["flag"]]
    tested = sum(1 for r in rs if r["enough"])
    if not tested:
        return []
    if not flagged:
        return [f"Behaviour (secondary): no difference survives correction over {tested} measure(s)."]
    out = []
    for r in flagged:
        more = "more" if r["delta"] > 0 else "less"
        what = (f"{r['label']} {more} often" if r["binary"] else f"{more} {r['label']}")
        out.append(f"Behaviour (secondary): {label_b} {what}, {_diff(r)} per task, over {r['tasks']} tasks.")
    return out


def as_json(rs: list[dict]) -> list[dict]:
    keep = ("key", "label", "binary", "tasks", "a", "b", "delta", "low", "high", "p_value", "p_holm", "flag")
    return [{k: (round(v, 5) if isinstance(v, float) else v) for k, v in r.items() if k in keep} for r in rs]
