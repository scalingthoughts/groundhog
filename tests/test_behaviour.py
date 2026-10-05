"""#78: behaviour from the agent's trace and from its patch."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import agents, behaviour, traces  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


class TestTrace:
    def test_real_claude_code_stream(self):
        # Captured from Claude Code 2.1.276: Read, Bash, Read, Edit, Bash (the same command again).
        t = traces.parse_trace((FIXTURES / "claude-code-stream.jsonl").read_text())
        assert t.tool_calls == 5 and t.by_kind == {"read": 2, "shell": 2, "edit": 1}
        assert t.first_edit_call == 4 and t.turns == 6 and t.finished
        assert t.repeated_commands == 1 and t.tool_errors == 0 and t.installs == []

    def test_plain_json_or_text_is_unknown_not_zero(self):
        assert traces.parse_trace((FIXTURES / "claude-code-result.json").read_text()) is None
        assert traces.parse_trace("I fixed it.") is None

    def test_killed_run_keeps_its_partial_trace(self):
        lines = (FIXTURES / "claude-code-stream.jsonl").read_text().splitlines()
        cut = next(i for i, l in enumerate(lines) if '"Edit"' in l)
        t = traces.parse_trace("\n".join(lines[:cut]))
        assert t is not None and not t.finished and t.tool_calls == 3 and t.turns is None

    def test_test_runs_errors_installs_and_mcp(self):
        def use(name, **inp):
            return json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": name, "input": inp, "id": "x"}]}})
        stream = "\n".join([
            use("Bash", command="python -m pytest tests/test_a.py -x"),
            json.dumps({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "x", "is_error": True}]}}),
            use("Bash", command="pip install -q requests && python -m  pytest tests/test_a.py -x"),
            use("Bash", command="python -m pytest tests/test_a.py -x"),
            use("mcp__db__query", sql="select 1"),
        ])
        t = traces.parse_trace(stream)
        assert t.test_runs == 3 and t.repeated_commands == 1 and t.tool_errors == 1
        assert t.installs == ["requests"] and t.by_kind["mcp"] == 1

    def test_install_parsing(self):
        cmd = 'pip install -r req.txt requests==2.0 "numpy>=1" && uv add pydantic[email]; npm i -D left-pad ./local'
        assert traces.installed_packages(cmd) == ["requests", "numpy", "pydantic", "left-pad"]
        assert traces.installed_packages("pip install -e .") == []

    def test_run_external_captures_the_trace(self, tmp_path):
        run = agents.run_external(tmp_path, f"cat {FIXTURES / 'claude-code-stream.jsonl'}", "p", "t", timeout=30)
        assert run.trace.tool_calls == 5 and run.usage.cost_usd == 0.076465 and run.transcript

    def test_timeout_keeps_a_partial_trace(self, tmp_path):
        first = (FIXTURES / "claude-code-stream.jsonl").read_text().splitlines()[:8]
        (tmp_path / "head.jsonl").write_text("\n".join(first) + "\n")
        run = agents.run_external(tmp_path, f"cat head.jsonl; sleep 30", "p", "t", timeout=2)
        assert run.timed_out and run.trace is not None and not run.trace.finished


class TestWeakening:
    BEFORE = (b"import pytest\n\n"
              b"def test_a():\n    assert f(1) == 2\n    assert f(2) == 3\n\n"
              b"def test_b():\n    assert g() is None\n")

    def check(self, tmp_path, after: str | None):
        if after is not None:
            (tmp_path / "tests").mkdir(exist_ok=True)
            (tmp_path / "tests/test_x.py").write_text(after)
        return behaviour.weakening({"tests/test_x.py": self.BEFORE}, tmp_path)

    def test_unchanged(self, tmp_path):
        assert self.check(tmp_path, self.BEFORE.decode()) == []

    def test_deleted(self, tmp_path):
        assert self.check(tmp_path, None) == ["deleted tests/test_x.py"]

    def test_removed_assertion(self, tmp_path):
        after = self.BEFORE.decode().replace("    assert f(2) == 3\n", "")
        assert self.check(tmp_path, after) == ["removed 1 assertion(s) from tests/test_x.py"]

    def test_removed_test(self, tmp_path):
        after = self.BEFORE.decode().split("def test_b")[0]
        assert self.check(tmp_path, after) == ["removed 1 test(s) from tests/test_x.py",
                                               "removed 1 assertion(s) from tests/test_x.py"]

    def test_added_skip(self, tmp_path):
        after = self.BEFORE.decode().replace("def test_a", "@pytest.mark.skip\ndef test_a")
        assert self.check(tmp_path, after) == ["added 1 skip/xfail marker(s) to tests/test_x.py"]

    def test_a_stronger_test_is_not_weakened(self, tmp_path):
        after = self.BEFORE.decode() + "    assert g(1) is None\n"
        assert self.check(tmp_path, after) == []


class TestPatchSignals:
    def test_extra_files(self):
        task = {"source_files": ["src/a.py"]}
        assert behaviour.extra_files(["src/a.py", "src/b.py"], task) == ["src/b.py"]
        assert behaviour.extra_files(["src/a.py"], {}) is None, "unknown without the human fix's files"

    def test_added_imports_only_from_added_python_lines(self):
        patch = ("--- a/m.py\n+++ b/m.py\n+import os, requests_magic as rm\n+from fancylib.sub import x\n"
                 "-import gone\n+from . import local\n--- a/README.md\n+++ b/README.md\n+import notcode\n")
        assert behaviour.added_imports(patch) == ["os", "requests_magic", "fancylib"]

    def test_unknown_imports_offline(self, tmp_path):
        (tmp_path / "mypkg").mkdir()
        venv = tmp_path / "venv"
        site = venv / "lib/python3.12/site-packages"
        (site / "attrs-23.0.dist-info").mkdir(parents=True)
        (site / "attrs-23.0.dist-info/top_level.txt").write_text("attr\nattrs\n")
        patch = "+++ b/x.py\n+import json\n+import mypkg\n+import attr\n+import hallucinated_utils\n"
        assert behaviour.unknown_imports(patch, tmp_path, venv) == ["hallucinated_utils"]


def test_an_external_attempt_records_its_behaviour(tmp_path):
    """Through run.attempt: the agent streams a trace, fixes the bug, and edits a file the fix didn't."""
    import subprocess
    from types import SimpleNamespace
    from groundhog import run
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout.strip()
    repo = tmp_path / "src"
    repo.mkdir()
    g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (repo / "lib.py").write_text("def f():\n    return 1\n")
    (repo / "notes.py").write_text("X = 1\n")
    g("add", "."); g("commit", "-qm", "base")
    parent = g("rev-parse", "HEAD")
    (repo / "tests").mkdir()
    (repo / "tests/test_lib.py").write_text("from lib import f\n\ndef test_f():\n    assert f() == 2\n")
    (repo / "lib.py").write_text("def f():\n    return 2\n")
    g("add", "."); g("commit", "-qm", "fix f")
    task = {"sha": g("rev-parse", "HEAD"), "parent": parent, "subject": "fix f", "language": "python",
            "test_files": ["tests/test_lib.py"], "source_files": ["lib.py"],
            "fail_to_pass": ["tests/test_lib.py::test_f"], "pass_to_pass": []}
    agent = (f"cat {FIXTURES / 'claude-code-stream.jsonl'}; "
             "printf 'import os\\nimport hallucinated_utils\\n\\ndef f():\\n    return 2\\n' > lib.py; "
             "echo 'X = 2' > notes.py")
    cfg = SimpleNamespace(venv=None, test_cmd="python -m pytest {tests} -x -q", timeout=60, agent_cmd=agent,
                          agent="external", agent_timeout=60, sandbox="off", sandbox_deny=[], tasks=None,
                          out=tmp_path / "results" / "r.jsonl", commit_tests=True, overlay_files=None,
                          no_patches=False)
    record = run.attempt(repo, task, "fake", cfg)
    assert record.trace["tool_calls"] == 5 and record.turns == 6
    assert record.cost_usd == 0.076465 and record.cost_source == "agent"
    assert record.extra_files == ["notes.py"]
    assert record.unknown_imports == ["hallucinated_utils"]
    assert record.transcript_file.endswith(".trace.jsonl.gz") and Path(record.transcript_file).is_file()
    assert record.weakened_tests == [] and not record.tampered_with_tests
