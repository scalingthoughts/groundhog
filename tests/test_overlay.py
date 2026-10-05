"""#79: A/B test instruction and config files (CLAUDE.md, AGENTS.md, .claude/) by git ref."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import demo, overlay  # noqa: E402
from groundhog.run import Workspace, changed_files, save_patch, Attempt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def config_repo(tmp_path: Path) -> Path:
    """A repo with CLAUDE.md and .claude/ on main, edited on a branch."""
    repo = tmp_path / "config"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@t"); git(repo, "config", "user.name", "t")
    (repo / "CLAUDE.md").write_text("Be careful.\n")
    (repo / ".claude").mkdir()
    (repo / ".claude/settings.json").write_text('{"a": 1}\n')
    (repo / "other.txt").write_text("not under test\n")
    git(repo, "add", "."); git(repo, "commit", "-qm", "base")
    git(repo, "checkout", "-qb", "new-rules")
    (repo / "CLAUDE.md").write_text("Be careful. Run the tests first.\n")
    git(repo, "commit", "-qam", "rules")
    git(repo, "checkout", "-q", "main")
    return repo


class TestResolve:
    def test_from_git_refs(self, tmp_path):
        repo = config_repo(tmp_path)
        paths = overlay.clean_paths("CLAUDE.md,.claude/")
        main = overlay.resolve("main", paths, repo)
        branch = overlay.resolve("new-rules", paths, repo)
        assert set(main.files) == {"CLAUDE.md", ".claude/settings.json"}, "only the paths under test"
        assert branch.files["CLAUDE.md"].endswith(b"Run the tests first.\n")
        assert main.hash != branch.hash
        assert overlay.resolve("main", paths, repo).hash == main.hash, "deterministic"

    def test_from_a_directory(self, tmp_path):
        d = tmp_path / "variant"
        (d / ".claude").mkdir(parents=True)
        (d / "CLAUDE.md").write_text("x\n")
        (d / ".claude" / "agents.json").write_text("{}\n")
        o = overlay.resolve(str(d), ["CLAUDE.md", ".claude"], tmp_path)
        assert set(o.files) == {"CLAUDE.md", ".claude/agents.json"}

    def test_unknown_ref_or_unsafe_path(self, tmp_path):
        repo = config_repo(tmp_path)
        with pytest.raises(overlay.OverlayError, match="neither a directory nor a git ref"):
            overlay.resolve("no-such-branch", ["CLAUDE.md"], repo)
        for bad in ("../x", "/etc/passwd", ".git/config", ""):
            with pytest.raises(overlay.OverlayError):
                overlay.clean_paths(bad)

    def test_write_and_load_round_trip(self, tmp_path):
        o = overlay.resolve("main", ["CLAUDE.md", ".claude"], config_repo(tmp_path))
        o.write(tmp_path / "ov")
        assert overlay.Overlay.load(tmp_path / "ov").hash == o.hash
        (tmp_path / "ov" / "files" / "CLAUDE.md").write_text("tampered\n")
        with pytest.raises(overlay.OverlayError, match="hash"):
            overlay.Overlay.load(tmp_path / "ov")


def task_repo(tmp_path: Path, own_claude: bool) -> tuple[Path, dict]:
    """A one-task repo whose parent commit may carry its own CLAUDE.md."""
    repo = tmp_path / "src"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@t"); git(repo, "config", "user.name", "t")
    (repo / "lib.py").write_text("def f():\n    return 1\n")
    if own_claude:
        (repo / "CLAUDE.md").write_text("The project's own, from history.\n")
        (repo / "old.md").write_text("unrelated\n")
    git(repo, "add", "."); git(repo, "commit", "-qm", "base")
    parent = git(repo, "rev-parse", "HEAD")
    (repo / "tests").mkdir()
    (repo / "tests/test_lib.py").write_text("from lib import f\n\ndef test_f():\n    assert f() == 2\n")
    (repo / "lib.py").write_text("def f():\n    return 2\n")
    git(repo, "add", "."); git(repo, "commit", "-qm", "fix f")
    return repo, {"sha": git(repo, "rev-parse", "HEAD"), "parent": parent,
                  "test_files": ["tests/test_lib.py"], "source_files": ["lib.py"],
                  "subject": "fix f", "language": "python"}


class TestWorkspace:
    @pytest.mark.parametrize("isolated", [False, True])
    def test_files_are_setup_not_agent_edits(self, tmp_path, isolated):
        repo, task = task_repo(tmp_path, own_claude=False)
        o = overlay.resolve("new-rules", ["CLAUDE.md", ".claude"], config_repo(tmp_path))
        ws = Workspace(repo, task, None, "python -m pytest {tests}", 30, isolated=isolated,
                       commit_tests=True, overlay=o)
        try:
            assert (ws.tree / "CLAUDE.md").read_text().endswith("Run the tests first.\n")
            assert (ws.tree / ".claude/settings.json").is_file()
            assert git(ws.tree, "status", "--porcelain") == "", "committed with the tests, so a tidy agent keeps them"
            (ws.tree / "lib.py").write_text("def f():\n    return 2\n")
            assert changed_files(ws) == ["lib.py"]
            record = Attempt(repo="r", task_id="t", subject="s", model="m")
            save_patch(ws, record, tmp_path / "patches")
            diff = Path(record.patch_file).read_text()
            assert "lib.py" in diff and "CLAUDE.md" not in diff and ".claude" not in diff
        finally:
            ws.close()

    def test_replace_removes_the_projects_own_copy(self, tmp_path):
        repo, task = task_repo(tmp_path, own_claude=True)
        empty = tmp_path / "empty"
        empty.mkdir()
        o = overlay.resolve(str(empty), ["CLAUDE.md"], tmp_path)  # this side has no CLAUDE.md
        ws = Workspace(repo, task, None, "python -m pytest {tests}", 30, isolated=True, commit_tests=True, overlay=o)
        try:
            assert not (ws.tree / "CLAUDE.md").exists(), "replace: the side's version or none"
            assert (ws.tree / "old.md").exists(), "paths not under test are untouched"
            assert changed_files(ws) == [], "the removal is setup, not an edit"
        finally:
            ws.close()

    def test_merge_keeps_the_projects_own_copy(self, tmp_path):
        repo, task = task_repo(tmp_path, own_claude=True)
        empty = tmp_path / "empty"
        empty.mkdir()
        o = overlay.resolve(str(empty), ["CLAUDE.md"], tmp_path, policy="merge")
        ws = Workspace(repo, task, None, "python -m pytest {tests}", 30, isolated=True, commit_tests=True, overlay=o)
        try:
            assert (ws.tree / "CLAUDE.md").read_text().startswith("The project's own")
        finally:
            ws.close()

    def test_files_may_not_overlap_the_tests(self, tmp_path):
        repo, task = task_repo(tmp_path, own_claude=False)
        o = overlay.Overlay(["tests"], {"tests/test_lib.py": b"def test_f(): pass\n"})
        with pytest.raises(ValueError, match="overlaps the task's tests"):
            Workspace(repo, task, None, "python -m pytest {tests}", 30, isolated=True, overlay=o)


def test_ab_differs_only_in_the_files(tmp_path):
    """Identical commands; the after side's CLAUDE.md says to fix the bug, and only it does."""
    repo = tmp_path / "demolib"
    demo.build_repo(repo)
    fixes = tmp_path / "fixes"
    log = git(repo, "log", "--format=%H %P").split("\n")
    for line in filter(None, log):
        sha, *parents = line.split()
        if parents:
            (fixes / parents[0] / "demolib").mkdir(parents=True, exist_ok=True)
            for name in ("text.py", "numbers.py"):
                blob = subprocess.run(["git", "-C", str(repo), "show", f"{sha}:demolib/{name}"], capture_output=True)
                if blob.returncode == 0:
                    (fixes / parents[0] / "demolib" / name).write_bytes(blob.stdout)
    cfg = tmp_path / "config"
    cfg.mkdir()
    git(cfg, "init", "-q", "-b", "main")
    git(cfg, "config", "user.email", "t@t"); git(cfg, "config", "user.name", "t")
    (cfg / "CLAUDE.md").write_text("Do nothing.\n")
    git(cfg, "add", "."); git(cfg, "commit", "-qm", "base")
    git(cfg, "checkout", "-qb", "fix-it")
    (cfg / "CLAUDE.md").write_text("FIX the bug.\n")
    git(cfg, "commit", "-qam", "rules")
    seen = tmp_path / "seen.txt"
    agent = (f'cat CLAUDE.md >> {seen}; P=$(git rev-list --max-parents=0 HEAD); '
             f'if grep -q FIX CLAUDE.md; then cp {fixes}/$P/demolib/*.py demolib/; fi')
    env = dict(os.environ, GROUNDHOG_CACHE=str(tmp_path / "cache"), PYTHONPATH=str(ROOT))
    work = tmp_path / "work"
    work.mkdir()
    args = [sys.executable, "-m", "groundhog", "ab", str(repo), "--agent-cmd", agent,
            "--files", "CLAUDE.md", "--before-files", "main", "--after-files", "fix-it",
            "--files-from", str(cfg), "--since", "10 years ago", "--no-color"]
    done = subprocess.run(args, cwd=work, env=env, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, done.stderr[-3000:]
    [out] = (work / ".groundhog" / "demolib" / "ab").glob("tasks-*/main-vs-fix-it")
    main = [json.loads(l) for l in (out / "main.jsonl").read_text().splitlines()]
    fix = [json.loads(l) for l in (out / "fix-it.jsonl").read_text().splitlines()]
    assert main and not any(r["solved"] for r in main)
    assert all(r["solved"] for r in fix), [(r["subject"], r["error"]) for r in fix]
    assert {r["overlay"] for r in main} != {r["overlay"] for r in fix}
    assert all(r["files_touched"] and "CLAUDE.md" not in r["files_touched"] for r in fix)
    text = seen.read_text()
    assert text.count("Do nothing.") == len(main) and text.count("FIX the bug.") == len(fix)
    setup = json.loads((out / "setups.json").read_text())
    assert setup["main"] == setup["fix-it"], "the commands are identical"
    assert setup["main files"] != setup["fix-it files"]

    # Change the branch's files: resuming would pool two setups, so it is refused.
    (cfg / "CLAUDE.md").write_text("FIX the bug, carefully.\n")
    git(cfg, "commit", "-qam", "edit")
    again = subprocess.run(args, cwd=work, env=env, capture_output=True, text=True, timeout=900)
    assert again.returncode == 2 and "the files for 'fix-it' changed" in again.stderr

    # Same files on both sides and the same command: nothing to compare.
    same = subprocess.run([*args[:7], "--files", "CLAUDE.md", "--before-files", "main", "--after-files", "main",
                           "--files-from", str(cfg), "--no-color"], cwd=work, env=env, capture_output=True, text=True)
    assert same.returncode == 2 and "identical" in same.stderr
