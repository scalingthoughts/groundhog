"""#78: behaviour as secondary outcomes, with the statistical guardrails the issue asks for."""

from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import compare, secondary, stats  # noqa: E402


def rec(task, solved=True, calls=None, broke=0, extra=None, seconds=60.0, **kw):
    r = {"task_id": task, "solved": solved, "subject": task, "fail_to_pass_passed": solved,
         "broke_pass_to_pass": broke, "tampered_with_tests": False, "error": "", "seconds": seconds,
         "files_touched": ["a.py"], "tools": {}, "agent": "external", "extra_files": extra,
         "unknown_imports": None, "weakened_tests": []}
    if calls is not None:
        r["trace"] = {"tool_calls": calls, "test_runs": 1, "repeated_commands": 0, "installs": [], "turns": 5}
    r.update(kw)
    return r


def by_key(rows):
    return {r["key"]: r for r in rows}


def test_a_real_difference_is_flagged():
    a = [rec(f"t{i}", calls=10 + i % 3) for i in range(30)]
    b = [rec(f"t{i}", calls=20 + i % 3) for i in range(30)]
    row = by_key(secondary.rows(a, b))["tool_calls"]
    assert row["flag"] and row["delta"] == 10 and row["low"] > 0


def test_mockup_noise_is_not_flagged():
    # The issue's warning: "tests modified 4% -> 17%" on ~30 tasks is mostly noise.
    a = [rec(f"t{i}", broke=1 if i == 0 else 0) for i in range(30)]
    b = [rec(f"t{i}", broke=1 if i in (1, 2, 3, 4, 5) else 0) for i in range(30)]
    row = by_key(secondary.rows(a, b))["broke_tests"]
    assert not row["flag"] and row["low"] < 0 < row["high"]


def test_identical_noise_rarely_flags_anything():
    rng = random.Random(7)
    flagged = 0
    for trial in range(60):
        a = [rec(f"t{i}", calls=rng.randint(5, 40), broke=int(rng.random() < 0.2),
                 seconds=rng.uniform(30, 300)) for i in range(30)]
        b = [rec(f"t{i}", calls=rng.randint(5, 40), broke=int(rng.random() < 0.2),
                 seconds=rng.uniform(30, 300)) for i in range(30)]
        flagged += any(r["flag"] for r in secondary.rows(a, b))
    assert flagged <= 6, f"{flagged}/60 null comparisons flagged something; Holm should keep it near 5%"


def test_too_few_tasks_say_so():
    a = [rec(f"t{i}", calls=5) for i in range(6)]
    b = [rec(f"t{i}", calls=50) for i in range(6)]
    rows = secondary.rows(a, b)
    assert not by_key(rows)["tool_calls"]["enough"] and not by_key(rows)["tool_calls"]["flag"]
    assert any("too few to tell" in line for line in secondary.table(rows, "a", "b"))


def test_unknown_is_skipped_not_zero():
    a = [rec(f"t{i}") for i in range(20)]           # no trace: tool calls unknown
    b = [rec(f"t{i}", calls=0) for i in range(20)]  # a trace that saw zero calls
    assert "tool_calls" not in by_key(secondary.rows(a, b))


def test_holm_is_applied_across_measures():
    assert stats.holm([0.01, 0.04, 0.03, 0.5]) == [0.04, 0.09, 0.09, 0.5]


def test_verdict_lines_never_headline_noise():
    a = [rec(f"t{i}", calls=12) for i in range(15)]
    b = [rec(f"t{i}", calls=12) for i in range(15)]
    lines = secondary.verdict_lines(secondary.rows(a, b), "old", "new")
    assert lines == ["Behaviour (secondary): no difference survives correction over 5 measure(s)."]


def test_plain_verdict_carries_flagged_behaviour():
    a = [rec(f"t{i}", calls=10) for i in range(20)]
    b = [rec(f"t{i}", calls=25) for i in range(20)]
    lost, won = compare.flips(a, b)
    text = "\n".join(compare.plain_verdict(stats.mcnemar(a, b), lost, won, "old", "new", a, b))
    assert "Behaviour (secondary): new more tool calls, +15.0 (+15.0 to +15.0) per task, over 20 tasks." in text
    assert text.splitlines()[1].startswith("They solved exactly the same tasks"), "solve rate stays the verdict"
