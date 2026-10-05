"""Effect sizes for ab and compare (#72): how much, how sure, using every repeat."""

from __future__ import annotations

import random
import sys
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import compare, stats  # noqa: E402


def rec(task, solved, **kw):
    return {"task_id": task, "solved": solved, "subject": f"Fix {task}", "fail_to_pass_passed": solved,
            "broke_pass_to_pass": kw.get("broke", 0), "tampered_with_tests": kw.get("edited", False),
            "error": "", "seconds": 1.0, "files_touched": [], "tools": {}}


def runs(pattern_a, pattern_b):
    """Each pattern: one string per task, one character per attempt ('1' solved, '0' not)."""
    a = [rec(f"t{i}", c == "1") for i, attempts in enumerate(pattern_a) for c in attempts]
    b = [rec(f"t{i}", c == "1") for i, attempts in enumerate(pattern_b) for c in attempts]
    return a, b


class TestSignFlip:
    @pytest.mark.parametrize("seed", range(20))
    def test_equals_exact_mcnemar_with_one_attempt_each(self, seed):
        rng = random.Random(seed)
        n = rng.randint(5, 60)
        a = [rec(f"t{i}", rng.random() < 0.6) for i in range(n)]
        b = [rec(f"t{i}", rng.random() < 0.6) for i in range(n)]
        assert stats.paired_effect(a, b).p_value == pytest.approx(stats.mcnemar(a, b).p_value)

    def test_exact_on_fractions(self):
        # Diffs +1/3, +1/3, -1/3: of 8 sign patterns, totals with |sum| >= 1/3 are all 8.
        assert stats.sign_flip_p([Fraction(1, 3)] * 2 + [Fraction(-1, 3)]) == 1.0
        # Five equal positive diffs: only all-plus and all-minus are as extreme.
        assert stats.sign_flip_p([Fraction(2, 3)] * 5) == pytest.approx(2 / 32)

    def test_no_differences(self):
        assert stats.sign_flip_p([Fraction(0)] * 4) == 1.0


class TestNewcombe:
    def test_case_study_shape(self):
        # 36 tasks: both 34, before-only 2. Hand-checked against Newcombe (1998) method 10.
        lo, hi = stats.newcombe_paired(both=34, b_only=0, a_only=2, neither=0)
        assert lo == pytest.approx(-0.1814, abs=1e-3) and hi == pytest.approx(0.0489, abs=1e-3)

    def test_interval_contains_the_estimate(self):
        lo, hi = stats.newcombe_paired(both=10, b_only=6, a_only=1, neither=3)
        assert lo < 5 / 20 < hi


class TestEffect:
    def test_identical_arms(self):
        a, b = runs(["1", "0", "1"], ["1", "0", "1"])
        e = stats.paired_effect(a, b)
        assert e.kind == "identical" and e.delta == 0 and e.p_value == 1.0

    def test_a_clear_win_has_an_interval_above_zero(self):
        a, b = runs(["0"] * 20, ["1"] * 20)
        e = stats.paired_effect(a, b)
        assert e.kind == "better" and e.low > 0 and e.method == "newcombe"

    def test_repeats_reveal_what_majority_vote_hides(self):
        # Every task: before 2/3, after 3/3. Majority vote calls both arms 100%.
        a, b = runs(["110"] * 12, ["111"] * 12)
        assert stats.mcnemar(a, b).discordant == 0, "majority vote sees no difference"
        e = stats.paired_effect(a, b)
        assert e.repeats and e.method == "bootstrap"
        assert e.delta == pytest.approx(1 / 3) and e.kind == "better" and e.low > 0

    def test_repeats_narrow_the_interval(self):
        one_a, one_b = runs(["1"] * 6 + ["0"] * 14, ["1"] * 10 + ["0"] * 10)
        many_a, many_b = runs(["1110"] * 6 + ["0000"] * 14, ["1111"] * 6 + ["1110"] * 4 + ["0000"] * 10)
        wide = stats.paired_effect(one_a, one_b)
        narrow = stats.paired_effect(many_a, many_b)
        assert narrow.high - narrow.low < wide.high - wide.low

    def test_bootstrap_is_deterministic(self):
        a, b = runs(["110", "100", "111", "000"] * 5, ["111", "110", "111", "100"] * 5)
        assert stats.paired_effect(a, b).as_dict() == stats.paired_effect(a, b).as_dict()

    def test_verdict_never_contradicts_the_interval(self):
        rng = random.Random(1)
        for _ in range(200):
            n = rng.randint(3, 40)
            a = [rec(f"t{i}", rng.random() < 0.5) for i in range(n)]
            b = [rec(f"t{i}", rng.random() < rng.choice((0.3, 0.5, 0.9))) for i in range(n)]
            e = stats.paired_effect(a, b)
            if e.kind == "better":
                assert e.low > 0
            if e.kind == "worse":
                assert e.high < 0
            if e.kind == "unclear":
                assert e.low <= 0 <= e.high


class TestRisks:
    def test_counts_intervals_and_paired_test(self):
        a = [rec(f"t{i}", True) for i in range(10)]
        b = [rec(f"t{i}", True, broke=1 if i < 6 else 0) for i in range(10)]
        broke = next(r for r in compare.risk_rows(a, b) if r["key"] == "broke_tests")
        assert (broke["a"], broke["b"]) == (0, 6)
        assert broke["b_ci"][0] > 0.2 and broke["p_value"] == pytest.approx(2 / 64)

    def test_verdict_with_repeats_reports_attempt_rates(self):
        a, b = runs(["110"] * 12, ["111"] * 12)
        lost, won = compare.flips(a, b)
        text = "\n".join(compare.plain_verdict(stats.mcnemar(a, b), lost, won, "old", "new", a, b))
        assert "old solved 67% of attempts, new 100%, on 12 tasks with repeats." in text
        assert "new is clearly better than old: its solve rate changed on 12 of 12 tasks" in text
        assert "Difference: new +33 points against old (95% interval" in text
