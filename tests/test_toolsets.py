"""Toolsets (#84): only the presentation of the built-in loop's tools changes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import ab, compare, models, run  # noqa: E402
from groundhog.models import Reply, ToolCall, Usage  # noqa: E402
from groundhog.run import ToolStats, Workspace  # noqa: E402
from groundhog.toolsets import PRESETS, Toolset, ToolsetError  # noqa: E402

# The four tools exactly as tools_for() returned them before #84.
BEFORE_84 = [
    {"name": "list_files", "description": "List files under a directory, relative to the repo root.",
     "schema": {"type": "object", "properties": {"path": {"type": "string", "description": "directory, default '.'"}}}},
    {"name": "read_file", "description": "Read a file from the repository.",
     "schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "write_file", "description": "Overwrite a source file with new contents. Test files are rejected.",
     "schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"]}},
    {"name": "run_tests", "description": "Run the task's test suite and return the output.",
     "schema": {"type": "object", "properties": {}}},
]
SYSTEM_BEFORE_84 = run.SYSTEM.replace("{run_tests}", "run_tests")


class TestPresets:
    def test_default_is_exactly_what_came_before(self):
        default = Toolset.load(None)
        assert default.schema() == BEFORE_84
        assert run.system_for(default) == SYSTEM_BEFORE_84
        assert "{" not in SYSTEM_BEFORE_84

    @pytest.mark.parametrize("name", sorted(p.stem for p in PRESETS.glob("*.json")))
    def test_every_preset_loads_and_explains_itself(self, name):
        t = Toolset.load(name)
        assert t.name == name and len(t.hash) == 12
        assert t.spec.get("notes"), "a preset says what it varies and what it can't match"

    def test_hashes_differ_by_presentation(self):
        hashes = {Toolset.load(p.stem).hash for p in PRESETS.glob("*.json")}
        assert len(hashes) == len(list(PRESETS.glob("*.json")))

    def test_a_file_and_its_preset_hash_the_same(self, tmp_path):
        path = tmp_path / "mine.json"
        path.write_text(json.dumps(Toolset.load("opaque").spec))
        assert Toolset.load(path).hash == Toolset.load("opaque").hash

    def test_unknown_name(self):
        with pytest.raises(ToolsetError, match="presets:"):
            Toolset.load("no-such-set")


class TestValidation:
    def spec(self, *tools):
        return {"name": "t", "tools": list(tools)}

    READ = {"name": "r", "action": "read_file", "params": {"path": {"name": "p"}}}
    LIST = {"name": "l", "action": "list_files", "params": {"path": {"name": "p"}}}
    WRITE = {"name": "w", "action": "write_file", "params": {"path": {"name": "p"}, "content": {"name": "c"}}}
    TEST = {"name": "t", "action": "run_tests"}

    def test_a_toolset_cannot_remove_an_action(self):
        with pytest.raises(ToolsetError, match="no tool reaches run_tests"):
            Toolset.from_spec(self.spec(self.READ, self.LIST, self.WRITE))

    def test_required_parameters_must_be_presented(self):
        with pytest.raises(ToolsetError, match="needs its 'content'"):
            Toolset.from_spec(self.spec(self.READ, self.LIST, self.TEST,
                                        {"name": "w", "action": "write_file", "params": {"path": {"name": "p"}}}))

    def test_duplicate_and_unknown(self):
        with pytest.raises(ToolsetError, match="two tools"):
            Toolset.from_spec(self.spec(self.READ, self.READ, self.LIST, self.WRITE, self.TEST))
        with pytest.raises(ToolsetError, match="unknown action"):
            Toolset.from_spec(self.spec({"name": "x", "action": "delete_file"}))

    def test_a_decoy_counts_as_a_tool(self):
        t = Toolset.from_spec(self.spec(self.READ, self.LIST, self.WRITE, self.TEST,
                                        {"name": "bash", "description": "Run a command.", "error": "no shell here"}))
        assert t.translate("bash", {"command": "ls"}) == (None, {}, "error: no shell here")
        assert "bash" in t.names


class TestTranslate:
    def test_opaque_maps_back(self):
        t = Toolset.load("opaque")
        assert t.translate("tool_c", {"arg_1": "a.py", "arg_2": "x"}) == ("write_file", {"path": "a.py", "content": "x"}, None)
        assert t.translate("tool_d", {}) == ("run_tests", {}, None)

    def test_default_names_are_unknown_under_another_set(self):
        action, _, error = Toolset.load("opaque").translate("read_file", {"path": "a.py"})
        assert action is None and error == "error: unknown tool read_file"

    def test_default_parameter_names_are_dropped(self):
        # Read takes file_path; a model that sends `path` gets the same feedback as a missing argument.
        assert Toolset.load("claude-code-style").translate("Read", {"path": "a.py"}) == ("read_file", {}, None)

    def test_dispatch_by_argument(self):
        t = Toolset.load("anthropic-editor-style")
        tool = "str_replace_based_edit_tool"
        assert t.translate(tool, {"command": "view", "path": "."}) == ("view", {"path": "."}, None)
        assert t.translate(tool, {"command": "create", "path": "a.py", "file_text": "x"}) == (
            "write_file", {"path": "a.py", "content": "x"}, None)
        assert "must be one of create, view" in t.translate(tool, {"command": "str_replace"})[2]
        assert "must be one of" in t.translate(tool, {"command": ["view"]})[2]

    def test_mentions_follow_the_set(self):
        assert Toolset.load("opaque").mention("run_tests") == "tool_d"
        assert Toolset.load("anthropic-editor-style").mention("write_file") == \
            "str_replace_based_edit_tool with command create"
        assert "tool_d" in run.system_for(Toolset.load("opaque"))


class TestUnknownCalls:
    def test_logged_with_name_and_arguments(self):
        stats = ToolStats()
        stats.record("bash", "error: unknown tool bash", 3, {"read_file"}, None, {"command": "cat setup.py"})
        assert stats.unknown_tool == 1
        assert stats.unknown_calls == [{"name": "bash", "args": '{"command": "cat setup.py"}', "turn": 3}]

    def test_the_log_is_capped(self):
        stats = ToolStats()
        for i in range(ToolStats.MAX_UNKNOWN_LOGGED + 5):
            stats.record("bash", "error: unknown tool bash", i, set(), None, {})
        assert stats.unknown_tool == ToolStats.MAX_UNKNOWN_LOGGED + 5
        assert len(stats.unknown_calls) == ToolStats.MAX_UNKNOWN_LOGGED

    def test_first_edit_follows_the_action_not_the_name(self):
        stats = ToolStats()
        stats.record("tool_c", "wrote a.py (1 bytes)", 4, {"tool_c"}, "write_file", {})
        assert stats.first_edit_turn == 4


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def task_repo(tmp_path: Path) -> tuple[Path, dict]:
    repo = tmp_path / "src"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    (repo / "lib.py").write_text("def f():\n    return 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "base")
    parent = git(repo, "rev-parse", "HEAD")
    (repo / "tests").mkdir()
    (repo / "tests/test_lib.py").write_text("from lib import f\n\ndef test_f():\n    assert f() == 2\n")
    (repo / "lib.py").write_text("def f():\n    return 2\n")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "fix f")
    return repo, {"sha": git(repo, "rev-parse", "HEAD"), "parent": parent, "test_files": ["tests/test_lib.py"],
                  "source_files": ["lib.py"], "subject": "fix f", "language": "python"}


FIX = "def f():\n    return 2\n"
# The same five actions, as each toolset spells them.
SCRIPTS = {
    "default": [("list_files", {"path": "."}), ("read_file", {"path": "lib.py"}),
                ("write_file", {"path": "lib.py", "content": FIX}), ("run_tests", {}),
                ("write_file", {"path": "tests/test_lib.py", "content": "x"})],
    "opaque": [("tool_a", {"arg_1": "."}), ("tool_b", {"arg_1": "lib.py"}),
               ("tool_c", {"arg_1": "lib.py", "arg_2": FIX}), ("tool_d", {}),
               ("tool_c", {"arg_1": "tests/test_lib.py", "arg_2": "x"})],
    "anthropic-editor-style": [
        ("str_replace_based_edit_tool", {"command": "view", "path": "."}),
        ("str_replace_based_edit_tool", {"command": "view", "path": "lib.py"}),
        ("str_replace_based_edit_tool", {"command": "create", "path": "lib.py", "file_text": FIX}),
        ("run_tests", {}),
        ("str_replace_based_edit_tool", {"command": "create", "path": "tests/test_lib.py", "file_text": "x"})],
}


class FakeChat:
    """Plays one script, one call per turn, then says it is done."""

    def __init__(self, script, seen):
        self.script, self.seen = list(script), seen
        self.usage = Usage()

    def say(self, text):
        self.seen.setdefault("said", []).append(text)

    def reply(self, tools):
        self.seen["tools"] = tools
        if not self.script:
            return Reply("DONE", [], Usage(), True)
        name, args = self.script.pop(0)
        return Reply("", [ToolCall(f"c{len(self.script)}", name, args)], Usage(), False)

    def give_results(self, results):
        self.seen.setdefault("results", []).extend(r for _, r in results)


def cfg_for(toolset: str, tmp_path: Path) -> SimpleNamespace:
    return SimpleNamespace(venv=None, test_cmd=f"{sys.executable} -m pytest -q -p no:cacheprovider {{tests}}",
                           timeout=60, max_turns=10, max_nudges=0, no_patches=True, commit_tests=True,
                           toolset_obj=Toolset.load(toolset), agent_cmd=None, overlay_files=None,
                           out=tmp_path / "r.jsonl")


@pytest.mark.parametrize("other", ["opaque", "anthropic-editor-style"])
def test_the_same_actions_behave_identically_under_two_toolsets(tmp_path, monkeypatch, other):
    repo, task = task_repo(tmp_path)
    outcome = {}
    for name in ("default", other):
        seen: dict = {}
        monkeypatch.setattr(run, "connect", lambda model, system, s=seen, n=name: (
            s.__setitem__("system", system) or FakeChat(SCRIPTS[n], s)))
        rec = run.attempt(repo, task, "fake:model", cfg_for(name, tmp_path), 0)
        results = [r.split("\n")[0] if r.startswith("TESTS") else r for r in seen["results"]]
        outcome[name] = (rec, results, seen)
    (a, ra, sa), (b, rb, sb) = outcome["default"], outcome[other]
    assert ra == rb, "every action returned the same thing"
    assert a.solved and b.solved
    assert a.files_touched == b.files_touched == ["lib.py"]
    for key in ("calls", "errors", "unknown_tool", "first_edit_turn"):
        assert a.tools[key] == b.tools[key], key
    assert ra[-1] == "error: test files are read-only for this task"
    assert (a.toolset, b.toolset) == ("default", other)
    assert a.toolset_hash == Toolset.load(None).hash and b.toolset_hash == Toolset.load(other).hash
    assert [t["name"] for t in sb["tools"]] == [t["name"] for t in Toolset.load(other).schema()]
    # The default prompt is the one every pre-#84 record was made with (study/dogfood).
    assert a.prompt_hash == "ffaf336128f3"
    renamed = Toolset.load(other).mention("run_tests") != "run_tests"
    assert (a.prompt_hash != b.prompt_hash) == renamed, "the prompt names the test runner in the set's words"


def test_unknown_calls_reach_the_record(tmp_path, monkeypatch):
    repo, task = task_repo(tmp_path)
    seen: dict = {}
    script = [("bash", {"command": "cat lib.py"}), ("str_replace_editor", {"path": "lib.py"})]
    monkeypatch.setattr(run, "connect", lambda model, system: FakeChat(script, seen))
    rec = run.attempt(repo, task, "fake:model", cfg_for("opaque", tmp_path), 0)
    assert [c["name"] for c in rec.tools["unknown_calls"]] == ["bash", "str_replace_editor"]
    assert json.loads(rec.tools["unknown_calls"][0]["args"]) == {"command": "cat lib.py"}


class TestProviders:
    def capture(self, chat):
        sent = {}

        def fake_post(url, headers, payload, timeout=180):
            sent.update(payload)
            if "input_schema" in json.dumps(payload):
                return {"content": [{"type": "text", "text": "DONE"}], "stop_reason": "end_turn",
                        "usage": {"input_tokens": 1, "output_tokens": 1}}
            return {"choices": [{"message": {"role": "assistant", "content": "DONE"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
        with mock.patch.object(models, "post", fake_post):
            chat.say("hi")
            chat.reply(Toolset.load("opaque-bare").schema())
        return sent["tools"]

    def test_anthropic_gets_the_presented_names_and_no_empty_descriptions(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
        tools = self.capture(models.connect("anthropic:claude-haiku-4-5", "sys"))
        assert [t["name"] for t in tools] == ["tool_a", "tool_b", "tool_c", "tool_d"]
        assert all("description" not in t for t in tools)
        assert "arg_2" in tools[2]["input_schema"]["properties"]

    @pytest.mark.parametrize("spec", ["deepseek:deepseek-chat", "ollama:qwen3:8b"])
    def test_openai_compatible_hosts_too(self, monkeypatch, spec):
        monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
        with mock.patch.object(models.urllib.request, "urlopen"):
            chat = models.connect(spec, "sys")
        tools = self.capture(chat)
        assert [t["function"]["name"] for t in tools] == ["tool_a", "tool_b", "tool_c", "tool_d"]
        assert all("description" not in t["function"] for t in tools)


class TestPooling:
    def rec(self, task, toolset, h, model="ollama:m"):
        return {"task_id": task, "model": model, "solved": True, "agent": "builtin",
                "toolset": toolset, "toolset_hash": h}

    def test_one_side_cannot_mix_toolsets(self):
        side = [self.rec("t1", "default", "aaa"), self.rec("t2", "opaque", "bbb")]
        assert "opaque" in compare.mixed_toolsets(side)

    def test_records_from_before_84_count_as_default(self):
        default = Toolset.load(None).hash
        side = [self.rec("t1", "", ""), self.rec("t2", "default", default)]
        assert compare.mixed_toolsets(side) == ""

    def test_external_agents_are_not_checked(self):
        side = [dict(self.rec("t1", "", ""), agent="claude-code"), self.rec("t2", "opaque", "bbb")]
        assert compare.mixed_toolsets(side) == ""

    def test_compare_refuses(self, tmp_path, monkeypatch, capsys):
        a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
        a.write_text("".join(json.dumps(r) + "\n" for r in
                             [self.rec("t1", "default", "aaa"), self.rec("t2", "opaque", "bbb")]))
        b.write_text(json.dumps(self.rec("t1", "opaque", "bbb")) + "\n")
        monkeypatch.setattr(sys, "argv", ["compare", str(a), str(b), "--no-color"])
        assert compare.main() == 2
        assert "different toolsets" in capsys.readouterr().err

    def test_ab_refuses_a_changed_toolset_under_the_same_label(self, tmp_path):
        old = {"default": "built-in loop, m", "opaque": "built-in loop, m", "tasks": "t", "task_set": "x",
               "commit_tests": True, "sandbox": "auto", "default toolset": "aaa", "opaque toolset": "bbb"}
        (tmp_path / "setups.json").write_text(json.dumps(old))
        new = dict(old, **{"opaque toolset": "ccc"})
        assert "toolset for 'opaque' changed" in ab.setup_mismatch(tmp_path / "setups.json", new)


def test_ab_needs_a_model_for_toolsets(tmp_path):
    repo, _ = task_repo(tmp_path)
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    done = subprocess.run([sys.executable, "-m", "groundhog", "ab", str(repo), "--agent-cmd", "true",
                           "--before-toolset", "default", "--after-toolset", "opaque"],
                          capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 2 and "--model" in done.stderr
    same = subprocess.run([sys.executable, "-m", "groundhog", "ab", str(repo), "--model", "ollama:m",
                           "--toolset", "opaque"], capture_output=True, text=True, env=env, timeout=60)
    assert same.returncode == 2 and "identical" in same.stderr
