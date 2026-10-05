"""#74: cost and time per arm, and the cost/quality line."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import compare, costs, stats  # noqa: E402


def rec(task, solved, cost=None, seconds=60.0, tokens=(0, 0)):
    return {"task_id": task, "solved": solved, "subject": f"Fix {task}", "fail_to_pass_passed": solved,
            "broke_pass_to_pass": 0, "tampered_with_tests": False, "error": "", "seconds": seconds,
            "files_touched": [], "tools": {}, "cost_usd": cost,
            "input_tokens": tokens[0], "output_tokens": tokens[1]}


def test_summary_per_arm():
    arm = costs.summarise([rec("a", True, 0.30, 10, (1000, 100)), rec("b", True, 0.10, 20),
                           rec("c", False, 0.20, 300)])
    assert arm.total_usd == 0.6 and arm.per_solve == 0.3
    assert arm.median_seconds == 20 and arm.p90_seconds == 300
    assert (arm.input_tokens, arm.output_tokens) == (1000, 100)


def test_partial_or_missing_cost_is_unknown_never_zero():
    assert costs.summarise([rec("a", True, None)]).total_usd is None
    partial = costs.summarise([rec("a", True, 0.5), rec("b", True, None)])
    assert partial.total_usd is None and partial.priced == 1
    assert costs.money(None) == "unknown"


def test_line_says_unknown_when_an_arm_has_no_cost():
    a = [rec(f"t{i}", True, 0.2) for i in range(5)]
    b = [rec(f"t{i}", True) for i in range(5)]
    line = costs.cost_line(stats.paired_effect(a, b), costs.summarise(a), costs.summarise(b), "old", "new")
    assert line.startswith("Cost: unknown for new")


def test_null_quality_never_claims_as_good():
    a = [rec(f"t{i}", i != 0, 0.30) for i in range(20)]
    b = [rec(f"t{i}", i != 1, 0.18) for i in range(20)]
    line = costs.cost_line(stats.paired_effect(a, b), costs.summarise(a), costs.summarise(b), "sonnet", "haiku")
    assert "No detectable quality difference (95% interval" in line
    assert "haiku at 40% less per solve ($0.32 vs $0.19)" in line
    assert "as good" not in line.replace("not evidence the two are equally good", "")


def test_clear_win_states_price():
    a = [rec(f"t{i}", False, 0.10) for i in range(20)] + [rec("w", True, 0.10)]
    b = [rec(f"t{i}", True, 0.25) for i in range(20)] + [rec("w", True, 0.25)]
    line = costs.cost_line(stats.paired_effect(a, b), costs.summarise(a), costs.summarise(b), "old", "new")
    # old solved one task, so its cost per solve is high: new is far cheaper per solve.
    assert line.startswith("new solves more (+95 points") and "at 88% less per solve ($2.10 vs $0.25)" in line


def test_nothing_solved_has_no_cost_per_solve():
    a = [rec(f"t{i}", False, 0.1) for i in range(5)]
    b = [rec(f"t{i}", True, 0.1) for i in range(5)]
    line = costs.cost_line(stats.paired_effect(a, b), costs.summarise(a), costs.summarise(b), "old", "new")
    assert "old solved nothing" in line


def test_plain_verdict_carries_the_cost_line():
    a = [rec(f"t{i}", True, 0.2) for i in range(6)]
    b = [rec(f"t{i}", True, 0.1) for i in range(6)]
    lost, won = compare.flips(a, b)
    text = "\n".join(compare.plain_verdict(stats.mcnemar(a, b), lost, won, "old", "new", a, b))
    assert "Same tasks solved; new at 50% less per solve" in text
