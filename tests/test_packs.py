"""`groundhog run --pack`: installed and bundled task packs."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import packs  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TASK = {"sha": "a" * 40, "parent": "b" * 40, "subject": "fix", "test_files": ["t.py"],
        "test_cmd": "pytest", "fail_to_pass": ["t.py::test"]}


def install(home: Path, name: str, version: str, url: str = "https://github.com/o/r") -> Path:
    where = home / "packs" / name / version
    where.mkdir(parents=True)
    data = (json.dumps(TASK) + "\n").encode()
    (where / "tasks.jsonl").write_bytes(data)
    (where / "warren.json").write_text(json.dumps({
        "name": name, "version": version, "task_count": 1,
        "source_repos": [{"url": url}], "sha256_tasks": hashlib.sha256(data).hexdigest()}))
    return where


def test_newest_version_by_semver(tmp_path):
    for v in ("0.2.0", "0.10.0", "0.9.1"):
        install(tmp_path, "p", v)
    pack = packs.locate("p", tmp_path)
    assert pack.version == "0.10.0" and pack.repo_url == "https://github.com/o/r"


def test_pinned_version(tmp_path):
    install(tmp_path, "p", "0.1.0")
    install(tmp_path, "p", "0.2.0")
    assert packs.locate("p@0.1.0", tmp_path).tasks == tmp_path / "packs/p/0.1.0/tasks.jsonl"


def test_missing_pack_says_how_to_install(tmp_path):
    with pytest.raises(packs.PackError, match="put it under .*packs/p/<version>"):
        packs.locate("p", tmp_path)
    install(tmp_path, "p", "0.1.0")
    with pytest.raises(packs.PackError, match="put it under .*packs/p/9.9.9"):
        packs.locate("p@9.9.9", tmp_path)


def test_edited_tasks_are_refused(tmp_path):
    where = install(tmp_path, "p", "0.1.0")
    (where / "tasks.jsonl").write_text(json.dumps({**TASK, "fail_to_pass": []}) + "\n")
    with pytest.raises(packs.PackError, match="no longer matches"):
        packs.locate("p", tmp_path)


def run(*args, home: Path):
    import os
    return subprocess.run([sys.executable, "-m", "groundhog", "run", *args], cwd=ROOT, capture_output=True,
                          text=True, env={**os.environ, "WARREN_HOME": str(home)}, timeout=120)


def test_cli_missing_pack(tmp_path):
    out = run("--pack", "nope", home=tmp_path)
    assert out.returncode == 2 and "packs/nope/<version>" in out.stderr


def test_cli_pack_and_tasks_conflict(tmp_path):
    out = run("--pack", "p", "--tasks", "x.jsonl", home=tmp_path)
    assert out.returncode == 2 and "alternatives" in out.stderr


def test_cli_repo_required_without_pack(tmp_path):
    out = run(home=tmp_path)
    assert out.returncode == 2 and "repo is required" in out.stderr


def test_cli_pack_supplies_tasks_and_repo(tmp_path):
    # A local repo stands in for the pack's source URL; the run gets as far as
    # reading the pack's task file, which proves both were wired through.
    repo = tmp_path / "r"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    install(tmp_path / "home", "p", "0.1.0", url=str(repo))
    out = run("--pack", "p", "--no-auto-env", "--models", "nonexistent:model", "--limit", "1",
              home=tmp_path / "home")
    assert "pack p 0.1.0: 1 tasks from" in out.stderr, out.stderr
    assert "no task file" not in out.stderr


def local_pack(tmp_path):
    repo = tmp_path / "r"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    where = install(tmp_path / "home", "p", "0.1.0", url=str(repo))
    return repo, where


def cli(cmd, *args, home: Path, cwd: Path):
    import os
    return subprocess.run([sys.executable, "-m", "groundhog", cmd, *args], cwd=cwd, capture_output=True,
                          text=True, env={**os.environ, "WARREN_HOME": str(home),
                                          "PYTHONPATH": str(ROOT)}, timeout=300)


def test_bench_pack_skips_mining_and_keeps_the_pack(tmp_path):
    _, where = local_pack(tmp_path)
    before = (where / "tasks.jsonl").read_bytes()
    out = cli("bench", "--pack", "p", "--agent-cmd", "true", "--limit", "1", "--no-auto-env", "--fresh",
              "--no-color", home=tmp_path / "home", cwd=tmp_path)
    assert "using pack p 0.1.0" in out.stderr, out.stderr
    assert "Mine commits" not in out.stderr
    assert (where / "tasks.jsonl").read_bytes() == before, "--fresh must not touch the pack"
    assert (tmp_path / ".groundhog" / "r" / "pack-p-0.1.0").is_dir()


def test_ab_pack_uses_the_packs_tasks(tmp_path):
    _, where = local_pack(tmp_path)
    out = cli("ab", "--pack", "p", "--before-cmd", "true", "--after-cmd", "false", "--limit", "1",
              "--no-color", home=tmp_path / "home", cwd=tmp_path)
    assert "building them from its history" not in out.stderr, out.stderr
    setups = json.loads((tmp_path / ".groundhog" / "r" / "ab" / "pack-p-0.1.0" / "before-vs-after" / "setups.json").read_text())
    assert setups["tasks"] == str(where / "tasks.jsonl")


SEEDS = ("attrs-pack", "click-pack", "httpx-pack", "jinja-pack", "marshmallow-pack", "rich-pack", "werkzeug-pack")


@pytest.mark.parametrize("name", SEEDS)
def test_bundled_packs_need_no_install_and_verify(tmp_path, name):
    pack = packs.locate(name, tmp_path)  # an empty WARREN_HOME
    assert pack.bundled and pack.version == "0.1.0"
    v = pack.manifest["validation"]
    assert v["recorded"] and v["stability_runs"] == 2 and v["groundhog_version"] == "0.3.0"
    assert pack.repo_url.startswith("https://github.com/")


def test_an_installed_pack_wins_over_the_bundled_one(tmp_path):
    install(tmp_path, "attrs-pack", "0.1.0", url="https://example.com/fork")
    pack = packs.locate("attrs-pack", tmp_path)
    assert not pack.bundled and pack.repo_url == "https://example.com/fork"


def test_groundhog_packs_lists_bundled_and_installed(tmp_path):
    install(tmp_path, "mine", "1.0.0")
    rows = {(r[0], r[3]) for r in packs.describe(tmp_path)}
    assert ("attrs-pack", "bundled") in rows and ("mine", "installed") in rows
