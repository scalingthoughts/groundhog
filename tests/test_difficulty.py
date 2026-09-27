"""Difficulty tiers (#62): a checkable score, a mining filter, and reports by tier."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import compare  # noqa: E402
from groundhog.mine import TIERS, difficulty  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def task(files=1, lines=10, tests=10, concurrency=False):
    return {"source_files": [f"f{i}.py" for i in range(files)], "source_lines_changed": lines,
            "test_lines_added": tests, "concurrency": concurrency}


@pytest.mark.parametrize("kw, tier", [
    (dict(), "easy"),                                            # 0 points
    (dict(lines=25), "easy"),                                    # 1
    (dict(lines=25, tests=40), "medium"),                        # 2
    (dict(files=2, lines=25, tests=40), "medium"),               # 3
    (dict(files=2, lines=25, tests=40, concurrency=True), "hard"),  # 4
    (dict(files=4, lines=90), "hard"),                           # 2 + 2
    (dict(tests=150), "medium"),                                 # 2
    (dict(files=3, lines=81, tests=152, concurrency=True), "hard"),  # the jinja trio task
])
def test_the_score_matches_its_docstring(kw, tier):
    assert difficulty(task(**kw)) == tier


def test_string_booleans_from_older_task_files_count():
    assert difficulty(task(files=2, lines=25, tests=40, concurrency="True")) == "hard"


def repo_with_commits(tmp_path: Path) -> Path:
    repo = tmp_path / "r"
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)
    repo.mkdir()
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (repo / "tests").mkdir()
    (repo / "a.py").write_text("x = 1\n"); (repo / "tests" / "test_a.py").write_text("def test_a(): pass\n")
    g("add", "."); g("commit", "-qm", "base")
    # small: 4 source lines, 3 test lines -> easy
    (repo / "a.py").write_text("x = 1\n" + "y = 2\n" * 4); (repo / "tests" / "test_a.py").write_text("def test_a(): pass\n" * 4)
    g("add", "."); g("commit", "-qm", "small change")
    # big: 5 files x 60 lines, 120 test lines -> hard, and over the default 5-file cap
    for i in range(6):
        (repo / f"m{i}.py").write_text("v = 0\n" * 60)
    (repo / "tests" / "test_m.py").write_text("def test_m(): pass\n" * 120)
    g("add", "."); g("commit", "-qm", "big change")
    return repo


def mine(repo: Path, out: Path, *extra: str) -> list[dict]:
    subprocess.run([sys.executable, "-m", "groundhog", "mine", str(repo), "--since", "10 years ago",
                    "--out", str(out), *extra], cwd=ROOT, check=True, capture_output=True)
    return [json.loads(l) for l in out.read_text().splitlines() if l.strip()]


def test_mining_records_the_tier_and_filters_by_it(tmp_path):
    repo = repo_with_commits(tmp_path)
    default = mine(repo, tmp_path / "all.jsonl")
    assert [(c["subject"], c["difficulty"]) for c in default] == [("small change", "easy")]
    # The big change touches 6 files: over the default cap, inside the raised one.
    hard = mine(repo, tmp_path / "hard.jsonl", "--min-difficulty", "hard")
    assert [(c["subject"], c["difficulty"]) for c in hard] == [("big change", "hard")]


def test_explicit_caps_still_win(tmp_path):
    repo = repo_with_commits(tmp_path)
    assert mine(repo, tmp_path / "h.jsonl", "--min-difficulty", "hard", "--max-source-files", "5") == []


def rec(t, solved, tier=""):
    return {"model": "m", "task_id": t, "subject": t, "solved": solved, "difficulty": tier,
            "fail_to_pass_passed": solved, "broke_pass_to_pass": 0, "tampered_with_tests": False,
            "error": "", "seconds": 1.0, "files_touched": [], "tools": {}}


def test_compare_breaks_results_down_by_tier():
    a = [rec("e1", True, "easy"), rec("e2", True, "easy"), rec("h1", True, "hard")]
    b = [rec("e1", True, "easy"), rec("e2", True, "easy"), rec("h1", False, "hard")]
    assert compare.by_difficulty(a, b) == [("easy", 2, 2, 2), ("hard", 1, 1, 0)]


def test_older_records_take_the_tier_from_the_task_file():
    a, b = [rec("t1", True)], [rec("t1", False)]
    tasks = {"t1": task(files=4, lines=90)}
    assert compare.by_difficulty(a, b, tasks) == [("hard", 1, 1, 0)]


def test_tiers_are_ordered():
    assert TIERS == ("easy", "medium", "hard")
