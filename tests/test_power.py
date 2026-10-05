"""Paired power (#73): how many tasks ab needs, and what a run could detect."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import ab, compare, stats  # noqa: E402
from groundhog.run import sample_tasks  # noqa: E402


def rec(task, solved, model="m", seconds=60.0, cost=None):
    return {"model": model, "task_id": task, "subject": f"Fix {task}", "solved": solved,
            "fail_to_pass_passed": solved, "broke_pass_to_pass": 0, "tampered_with_tests": False,
            "error": "", "seconds": seconds, "cost_usd": cost, "files_touched": [], "tools": {}}


class TestTasksFor:
    def test_matches_connor_for_one_attempt(self):
        # Connor (1987): n = (z_a sqrt(pd) + z_b sqrt(pd - E^2))^2 / E^2.
        # Discordant share 0.2, effect 0.1: (1.95996*0.44721 + 0.84162*0.43589)^2 / 0.01 = 154.6.
        assert stats.tasks_for(0.10, 0.20 - 0.01) == 155

    def test_sign_of_the_effect_does_not_matter(self):
        assert stats.tasks_for(-0.1, 0.19) == stats.tasks_for(0.1, 0.19)

    def test_smaller_effects_and_more_noise_need_more_tasks(self):
        assert stats.tasks_for(0.05, 0.1) > stats.tasks_for(0.10, 0.1)
        assert stats.tasks_for(0.10, 0.2) > stats.tasks_for(0.10, 0.1)

    def test_no_effect_needs_nothing(self):
        assert stats.tasks_for(0.0, 0.1) == 0

    def test_round_trip_with_power(self):
        n = stats.tasks_for(0.08, 0.12)
        assert stats.power_of(n, 0.08, 0.12) >= 0.80 > stats.power_of(n - 3, 0.08, 0.12)


class TestDetectable:
    def test_36_tasks_one_attempt_only_sees_about_20_points(self):
        # study/power: 36 x 1 needs about a 20-point change.
        assert 0.18 < stats.detectable(36) < 0.22

    def test_repeats_and_tasks_both_help(self):
        assert stats.detectable(36, 0.0, 5) < stats.detectable(36, 0.0, 1)
        assert stats.detectable(200) < stats.detectable(36)

    def test_measured_noise_is_never_ignored(self):
        assert stats.detectable(36, 0.3) > stats.detectable(36, 0.0)

    def test_floor(self):
        assert stats.diff_floor(0.1) == pytest.approx(0.09)
        assert stats.diff_floor(-0.1, 3) == pytest.approx(0.03)

    def test_too_few_tasks(self):
        assert stats.detectable(1) == 1.0


class TestNoise:
    def test_one_attempt_has_no_luck_estimate(self):
        a = [rec(f"t{i}", True) for i in range(6)]
        b = [rec(f"t{i}", i % 2 == 0) for i in range(6)]
        nz = stats.noise(a, b)
        assert nz.repeats == 1 and nz.within is None and nz.at(5) == nz.variance
        assert nz.variance == pytest.approx(0.3)  # d is 0,-1,0,-1,0,-1

    def test_deterministic_tasks_have_no_luck(self):
        a = [rec(f"t{i}", i < 3) for i in range(6) for _ in range(3)]
        nz = stats.noise(a, a)
        assert nz.within == 0 and nz.between == 0 and nz.variance == 0

    def test_coin_flips_are_all_luck(self):
        a = [rec(f"t{i}", k % 2 == 0) for i in range(8) for k in range(2)]
        b = [rec(f"t{i}", k % 2 == 1) for i in range(8) for k in range(2)]
        nz = stats.noise(a, b)
        assert nz.repeats == 2
        assert nz.within == pytest.approx(1.0)  # 0.5 per side, unbiased with n = 2
        assert nz.between == 0 and nz.at(5) == pytest.approx(0.2)


def test_one_task_still_counts_its_repeats():
    a = [rec("t0", True) for _ in range(2)]
    assert stats.noise(a, a).repeats == 2


class TestVerdict:
    def verdict(self, a, b):
        lost, won = compare.flips(a, b)
        return "\n".join(compare.plain_verdict(stats.mcnemar(a, b), lost, won, "old", "new", a, b))

    def test_an_unclear_result_says_what_it_could_have_seen(self):
        a = [rec(f"t{i}", True) for i in range(36)]
        b = [rec(f"t{i}", i >= 3) for i in range(36)]
        text = self.verdict(a, b)
        assert "With 36 tasks × 1 attempt, this run reliably detects only changes of about" in text
        assert "ab --plan" in text

    def test_with_repeats_it_says_what_five_would_see(self):
        a = [rec(f"t{i}", k != 0 or i % 4) for i in range(20) for k in range(2)]
        b = [rec(f"t{i}", k != 1 or i % 3) for i in range(20) for k in range(2)]
        assert "With --repeats 5 on the same tasks: about" in self.verdict(a, b)

    def test_a_clear_result_has_no_power_note(self):
        a = [rec(f"t{i}", True) for i in range(10)]
        b = [rec(f"t{i}", False) for i in range(10)]
        assert "reliably detects" not in self.verdict(a, b)

    def test_power_in_the_json(self, tmp_path, monkeypatch):
        pa, pb, out = tmp_path / "a.jsonl", tmp_path / "b.jsonl", tmp_path / "c.json"
        import json
        pa.write_text("".join(json.dumps(rec(f"t{i}", True)) + "\n" for i in range(20)))
        pb.write_text("".join(json.dumps(rec(f"t{i}", i > 1)) + "\n" for i in range(20)))
        monkeypatch.setattr(sys, "argv", ["compare", str(pa), str(pb), "--json", str(out), "--no-color"])
        compare.main()
        power = json.loads(out.read_text())["power"]
        assert power["tasks"] == 20 and power["repeats"] == 1
        assert 0.2 < power["detectable"] < 0.4
        assert power["tasks_for_this_change"] > 20


class TestPlan:
    CFG = SimpleNamespace(seed=7)

    def test_noisy_pilot_needs_many_tasks(self):
        a = [rec(f"t{i}", k == 0, cost=0.2) for i in range(6) for k in range(2)]
        b = [rec(f"t{i}", (k == 1) != (i == 0), cost=0.2) for i in range(6) for k in range(2)]
        text = "\n".join(ab.plan_lines(a, b, "old", "new", 40, 0.10, self.CFG))
        assert "Plan, from a pilot of 6 tasks × 2 attempts per setup" in text
        assert "To detect a change of 10 points" in text
        assert "cost" in text and "more than the 40 tasks you have" in text

    def test_quiet_pilot_suggests_a_design(self):
        a = [rec(f"t{i}", i < 4) for i in range(6) for _ in range(2)]
        text = "\n".join(ab.plan_lines(a, a, "old", "new", 400, 0.10, self.CFG))
        assert "Suggested: groundhog ab ... --repeats" in text and "--seed 7" in text
        assert "cost" not in text  # no cost recorded, so none guessed

    def test_ceiling_warns_that_gains_cannot_show(self):
        a = [rec(f"t{i}", True) for i in range(6) for _ in range(2)]
        text = "\n".join(ab.plan_lines(a, a, "old", "new", 36, 0.10, self.CFG))
        assert "can catch a regression but can't show an improvement" in text

    def test_empty_pilot(self):
        assert "nothing to plan from" in "\n".join(ab.plan_lines([], [], "a", "b", 10, 0.1, self.CFG))


class TestSample:
    TASKS = [{"sha": f"{i:040x}"} for i in range(30)]

    def test_same_seed_same_tasks_whatever_the_order(self):
        assert sample_tasks(self.TASKS, 5, 1) == sample_tasks(list(reversed(self.TASKS)), 5, 1)
        assert sample_tasks(self.TASKS, 5, 1) != sample_tasks(self.TASKS, 5, 2)

    def test_not_the_first_n(self):
        assert sample_tasks(self.TASKS, 5, 1) != self.TASKS[:5]

    def test_more_than_there_are(self):
        assert sample_tasks(self.TASKS, 50, 1) == self.TASKS
