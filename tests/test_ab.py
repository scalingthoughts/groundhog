"""groundhog ab: one change to the agent, the same tasks before and after."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import ab, compare, demo  # noqa: E402
from groundhog.stats import mcnemar  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class TestPieces:
    def test_labels_come_from_the_model_flag(self):
        assert ab.label_for("--model claude-sonnet-5", "before") == "claude-sonnet-5"
        assert ab.label_for("--effort high --model=claude-haiku-4-5", "after") == "claude-haiku-4-5"
        assert ab.label_for("--allowedTools Read", "after") == "after"
        assert ab.label_for("-m openai/gpt 5", "x") == "openai-gpt"

    def test_sides_take_turns_going_first(self):
        assert [ab.order(i, "a", "b") for i in range(3)] == [("a", "b"), ("b", "a"), ("a", "b")]

    def test_flags_are_appended_to_the_agent_command(self):
        cfg = SimpleNamespace(agent=None, agent_cmd="claude -p {prompt}", before="--model x",
                              after="--model y", before_cmd=None, after_cmd=None)
        assert ab.arm_commands(cfg) == ("claude -p {prompt} --model x", "claude -p {prompt} --model y")

    def test_whole_commands_win(self):
        cfg = SimpleNamespace(agent=None, agent_cmd=None, before="", after="",
                              before_cmd="aider {prompt}", after_cmd="codex {prompt}")
        assert ab.arm_commands(cfg) == ("aider {prompt}", "codex {prompt}")


def rec(task, solved, **kw):
    return {"model": kw.pop("model", "m"), "task_id": task, "subject": f"Fix {task}", "solved": solved,
            "fail_to_pass_passed": kw.pop("target", solved), "broke_pass_to_pass": kw.pop("broke", 0),
            "tampered_with_tests": False, "error": "", "seconds": 1.0, "files_touched": [], "tools": {}}


class TestPlainVerdict:
    def verdict(self, a, b):
        lost, won = compare.flips(a, b)
        return "\n".join(compare.plain_verdict(mcnemar(a, b), lost, won, "old", "new", a, b))

    def test_no_clear_difference_names_the_tasks_to_read(self):
        a = [rec(f"t{i}", True) for i in range(10)]
        b = [rec(f"t{i}", i >= 2, target=True, broke=2 if i < 2 else 0) for i in range(10)]
        text = self.verdict(a, b)
        assert "old solved 10/10, new solved 8/10." in text
        assert "No clear difference: 2 task(s) got worse and 0 got better" in text
        assert "Got worse with new:" in text and "target passed, broke 2 other test(s)" in text
        assert "Attempts that broke other tests: old 0%, new 20%." in text

    def test_a_clear_regression_says_so(self):
        a = [rec(f"t{i}", True) for i in range(10)]
        b = [rec(f"t{i}", False) for i in range(10)]
        assert "new is clearly worse than old" in self.verdict(a, b)

    def test_identical_runs(self):
        a = [rec(f"t{i}", i % 2 == 0) for i in range(6)]
        assert "exactly the same tasks" in self.verdict(a, a)


def test_end_to_end_on_the_demo_repo(tmp_path):
    repo = tmp_path / "demolib"
    demo.build_repo(repo)
    # The "after" agent copies each task's real fix from a folder outside the
    # repo, keyed by the parent commit it starts from: it should solve
    # everything. The "before" agent does nothing.
    fixes = tmp_path / "fixes"
    log = subprocess.run(["git", "-C", str(repo), "log", "--format=%H %P"], capture_output=True,
                         text=True, check=True).stdout.split("\n")
    for line in filter(None, log):
        sha, *parents = line.split()
        if parents:
            (fixes / parents[0] / "demolib").mkdir(parents=True, exist_ok=True)
            for name in ("text.py", "numbers.py"):
                blob = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:demolib/{name}"],
                                      capture_output=True)
                if blob.returncode == 0:
                    (fixes / parents[0] / "demolib" / name).write_bytes(blob.stdout)
    honest = f'P=$(git rev-list --max-parents=0 HEAD); cp {fixes}/$P/demolib/*.py demolib/'
    env = dict(os.environ, GROUNDHOG_CACHE=str(tmp_path / "cache"), PYTHONPATH=str(ROOT))
    work = tmp_path / "work"
    work.mkdir()
    done = subprocess.run(
        [sys.executable, "-m", "groundhog", "ab", str(repo), "--before-cmd", "true", "--after-cmd", honest,
         "--labels", "idle,honest", "--since", "10 years ago", "--commit-tests", "--no-color"],
        cwd=work, env=env, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, done.stderr[-3000:]
    out = work / ".groundhog" / "demolib" / "ab" / "idle-vs-honest"
    idle = [json.loads(l) for l in (out / "idle.jsonl").read_text().splitlines()]
    hon = [json.loads(l) for l in (out / "honest.jsonl").read_text().splitlines()]
    assert idle and len(idle) == len(hon)
    assert not any(r["solved"] for r in idle)
    assert all(r["solved"] for r in hon), [(r["subject"], r["error"]) for r in hon]
    assert all(r["tests_committed"] for r in idle + hon)
    assert f"idle solved 0/{len(idle)}, honest solved {len(hon)}/{len(hon)}." in done.stderr
    assert "Got better with honest:" in done.stderr
    assert (out / "compare.txt").read_text().startswith("\n") or "PASS RATE" in (out / "compare.txt").read_text()
    assert json.loads((out / "setups.json").read_text())["honest"] == honest
    # A second run resumes: nothing new is attempted.
    again = subprocess.run(
        [sys.executable, "-m", "groundhog", "ab", str(repo), "--before-cmd", "true", "--after-cmd", honest,
         "--labels", "idle,honest", "--commit-tests", "--no-color"],
        cwd=work, env=env, capture_output=True, text=True, timeout=900)
    assert again.returncode == 0
    assert len((out / "honest.jsonl").read_text().splitlines()) == len(hon)
