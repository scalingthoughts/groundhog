"""#83: recover the cost of attempts killed by the timeout, as a lower bound."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import costs, stats, traces  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
STREAM = (FIXTURES / "claude-code-stream.jsonl").read_text()
REPORTED = 0.076465  # Claude Code's own total for this recorded run


def test_message_usage_is_counted_once_and_matches_the_result():
    t = traces.parse_trace(STREAM)
    [(model, u)] = t.token_usage.items()
    result = next(json.loads(l) for l in STREAM.splitlines() if '"type": "result"' in l)["usage"]
    assert model == "claude-haiku-4-5-20251001"
    assert u["input"] == result["input_tokens"]
    assert u["cache_read"] == result["cache_read_input_tokens"]
    assert u["cache_write_1h"] + u["cache_write_5m"] == result["cache_creation_input_tokens"]
    assert u["output"] < result["output_tokens"], "streamed output counts are a snapshot, hence a lower bound"


def test_partial_cost_is_a_close_lower_bound():
    cost = traces.partial_cost(traces.parse_trace(STREAM))
    assert 0.9 * REPORTED < cost <= REPORTED


def test_a_killed_stream_still_has_a_cost():
    lines = STREAM.splitlines()
    cut = next(i for i, l in enumerate(lines) if '"Edit"' in l)
    t = traces.parse_trace("\n".join(lines[:cut]))
    assert not t.finished and 0 < traces.partial_cost(t) < REPORTED


def test_five_minute_cache_writes_cost_less_than_one_hour_writes():
    def stream(split):
        return json.dumps({"type": "assistant", "message": {"id": "m", "model": "claude-haiku-4-5", "content": [],
                           "usage": {"input_tokens": 0, "cache_creation_input_tokens": 1_000_000,
                                     "cache_read_input_tokens": 0, "output_tokens": 0, "cache_creation": split}}})
    hour = traces.partial_cost(traces.parse_trace(stream({"ephemeral_1h_input_tokens": 1_000_000})))
    five = traces.partial_cost(traces.parse_trace(stream({"ephemeral_5m_input_tokens": 1_000_000})))
    assert hour == pytest.approx(2.0) and five == pytest.approx(1.25)


def test_unpriced_model_is_unknown():
    s = json.dumps({"type": "assistant", "message": {"id": "m", "model": "someone-elses-model", "content": [],
                    "usage": {"input_tokens": 5, "output_tokens": 5}}})
    assert traces.partial_cost(traces.parse_trace(s)) is None


def test_attempt_killed_by_the_timeout_records_a_partial_cost(tmp_path):
    import subprocess
    from types import SimpleNamespace
    from groundhog import run
    repo = tmp_path / "src"
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout.strip()
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (repo / "lib.py").write_text("def f():\n    return 1\n")
    g("add", "."); g("commit", "-qm", "base")
    parent = g("rev-parse", "HEAD")
    (repo / "tests").mkdir()
    (repo / "tests/test_lib.py").write_text("from lib import f\n\ndef test_f():\n    assert f() == 2\n")
    (repo / "lib.py").write_text("def f():\n    return 2\n")
    g("add", "."); g("commit", "-qm", "fix")
    task = {"sha": g("rev-parse", "HEAD"), "parent": parent, "subject": "fix", "language": "python",
            "test_files": ["tests/test_lib.py"], "source_files": ["lib.py"],
            "fail_to_pass": ["tests/test_lib.py::test_f"], "pass_to_pass": []}
    head = "\n".join(STREAM.splitlines()[:9])
    (tmp_path / "head.jsonl").write_text(head + "\n")
    cfg = SimpleNamespace(venv=None, test_cmd="python -m pytest {tests} -x -q", timeout=60,
                          agent_cmd=f"cat {tmp_path / 'head.jsonl'}; sleep 60", agent="external", agent_timeout=3,
                          sandbox="off", sandbox_deny=[], tasks=None, out=tmp_path / "r" / "r.jsonl",
                          commit_tests=True, overlay_files=None, no_patches=False)
    record = run.attempt(repo, task, "fake", cfg)
    assert "timed out" in record.error
    assert record.cost_source == "partial" and 0 < record.cost_usd < REPORTED
    assert record.input_tokens > 0 and record.trace["finished"] is False


def arm(cost, solved=3, partial=0):
    return costs.ArmCost(attempts=3, solved=solved, priced=3, unpriced_timeouts=0, total_usd=cost,
                         median_seconds=1, p90_seconds=1, input_tokens=None, output_tokens=None, partial=partial)


class TestLowerBoundClaims:
    def test_exact_both_sides(self):
        assert costs.price_phrase(arm(3.0), arm(1.5)) == "50% less per solve"

    def test_partial_side_already_dearer_can_say_at_least(self):
        assert costs.price_phrase(arm(1.0), arm(2.0, partial=1)) == "at least 2.0x the cost per solve"

    def test_partial_side_looking_cheaper_says_nothing(self):
        assert costs.price_phrase(arm(2.0), arm(1.0, partial=1)) is None

    def test_partial_baseline_bounds_the_other_way(self):
        assert costs.price_phrase(arm(2.0, partial=1), arm(1.0)) == "at least 50% less per solve"
        assert costs.price_phrase(arm(1.0, partial=1), arm(2.0)) is None

    def test_line_and_table_mark_the_bound(self):
        a = [{"task_id": f"t{i}", "solved": True} for i in range(3)]
        e = stats.paired_effect(a, a)
        line = costs.cost_line(e, arm(2.0), arm(1.0, partial=1), "old", "new")
        assert "lower bound" in line and "can't be told" in line and "≥$0.33" in line
        table = "\n".join(costs.table(arm(2.0), arm(1.0, partial=1), "old", "new"))
        assert "≥$1.00" in table and "lower bound" in table
