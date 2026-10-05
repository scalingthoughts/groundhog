#!/usr/bin/env python3
"""Race models against validated tasks.

Each model gets the repo at the parent commit with the new tests already in
place, plus the failing test output. It may read and write source files but not
the tests. When it stops, we run the tests once more and that is the score --
no partial credit, no judge model, no rubric.
"""

from __future__ import annotations

import argparse
import json
import hashlib
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .agents import AgentMissing, build_prompt, describe_presets, preset, run_external
from .environment import DetectionFailed, cache_root, detect, ensure
from . import sandbox as sandboxing
from .models import ProviderError, Usage, connect, price_of
from . import packs
from .validate import (git, grade, link_node_modules, passing, results_for, run, source_roots,
                       tail, verbose_form, wrap)

SYSTEM = """You are fixing a bug in a real codebase.

A test suite has been added that fails. Your job is to change the source code so
those tests pass. Work directly in the repository using the tools provided.

Rules:
- Do NOT modify any test file. Changing the tests is failing the task.
- Make the smallest change that genuinely fixes the problem.
- Use {run_tests} to check your work before you finish.
- When the tests pass, say DONE and stop."""

MAX_FILE_BYTES = 120_000


def system_for(toolset) -> str:
    """The default system prompt, naming the test runner as the toolset presents it.

    With the default toolset this is the prompt as it always was, so earlier
    prompt hashes still match.
    """
    return SYSTEM.replace("{run_tests}", toolset.mention("run_tests"))

# `git worktree add` and `remove` on the same repository race on .git/index.lock
# and fail intermittently when run concurrently. Everything else an attempt
# does happens inside its own worktree and needs no coordination.
WORKTREE_LOCK = threading.Lock()


@dataclass
class ToolStats:
    """How an attempt went, not just whether it succeeded.

    Solve rate on 100 tasks gives 100 observations, mostly zeros for a small
    model. The same runs produce thousands of tool calls, and those differ
    between models even when nobody solves anything -- which is the only way to
    measure a laptop-sized model, or to detect an effect too small to move a
    pass rate.
    """

    calls: int = 0
    errors: int = 0              # a tool returned an error string
    unknown_tool: int = 0        # called something that does not exist
    malformed_args: int = 0      # arguments were not a usable object
    recovered_from_text: int = 0 # tool call arrived as prose, not a tool_call
    first_edit_turn: int | None = None
    by_name: dict[str, int] = field(default_factory=dict)
    # Every call to a tool that doesn't exist, with its exact name and arguments
    # (#84): which names a model reaches for is the finding, not just how often.
    unknown_calls: list[dict] = field(default_factory=list)

    MAX_UNKNOWN_LOGGED = 50

    def record(self, name: str, result: str, turn: int, known: set[str],
               action: str | None = None, args: dict | None = None) -> None:
        """One call as the model made it. `action` is what it dispatched to, when
        a toolset renamed it; without one the name is taken to be the action."""
        self.calls += 1
        self.by_name[name] = self.by_name.get(name, 0) + 1
        if name not in known:
            self.unknown_tool += 1
            if len(self.unknown_calls) < self.MAX_UNKNOWN_LOGGED:
                try:
                    shown = json.dumps(args or {}, sort_keys=True)
                except (TypeError, ValueError):
                    shown = repr(args)
                self.unknown_calls.append({"name": name, "args": shown[:500], "turn": turn})
        if result.startswith("error:"):
            self.errors += 1
            if "arguments" in result or "no such" in result:
                self.malformed_args += 1
        elif (action or name) == "write_file" and self.first_edit_turn is None:
            self.first_edit_turn = turn


@dataclass
class Attempt:
    repo: str
    task_id: str
    subject: str
    model: str
    run_index: int = 0
    solved: bool = False
    turns: int = 0
    seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    overlay: str = ""  # hash of the instruction/config files laid over the workspace (#79)
    # "agent": the agent's own report; "groundhog": tokens priced by Groundhog;
    # "partial": priced from a killed agent's stream, a lower bound (#83)
    cost_source: str = ""
    cache_read_tokens: int = 0  # part of input_tokens served from the prompt cache
    nudges: int = 0
    agent: str = "builtin"
    sandbox: str = ""  # external agents: "sandbox-exec", "bwrap" or "none" (#57)
    tests_committed: bool = False  # the task's tests arrived as a commit, not as uncommitted changes
    difficulty: str = ""  # the task's tier, easy | medium | hard (mine.difficulty)
    renamed_tests: list[str] = field(default_factory=list)  # passed under a new test ID; not counted as broken
    broke_pass_to_pass: int = 0
    fail_to_pass_passed: bool = False  # would a FAIL_TO_PASS-only harness call this solved?
    p2p_scope: str = "file"
    manifest: str = ""
    patch_file: str = ""
    tools: dict = field(default_factory=dict)
    tampered_with_tests: bool = False
    # Behaviour (#78). None means unknown, never zero: an agent that doesn't stream
    # its events has unseen tool calls, not none.
    trace: dict | None = None             # tool calls by kind, errors, test runs, retries, installs
    transcript_file: str = ""             # the agent's own event stream, gzipped beside the patch
    extra_files: list[str] | None = None  # changed files the human fix did not touch
    weakened_tests: list[str] = field(default_factory=list)  # how an edited test got easier
    unknown_imports: list[str] | None = None  # imports nothing offline provides (Python)
    error: str = ""
    files_touched: list[str] = field(default_factory=list)
    prompt_hash: str = ""  # sha256[:12] of the system prompt; two arms of an ablation must differ here
    toolset: str = ""       # built-in loop: the toolset's name (#84); empty for external agents
    toolset_hash: str = ""  # sha256[:12] of the toolset; attempts under different toolsets never pool


class Workspace:
    """A checkout the model is allowed to edit, with the tests write-protected."""

    def __init__(self, repo: Path, task: dict, venv: Path | None, test_cmd: str, timeout: int,
                 isolated: bool = False, commit_tests: bool = False, overlay=None):
        self.repo = repo
        self.isolated = isolated
        self.task = task
        self.venv = venv
        self.timeout = timeout
        # No task id in the name: the id is the fix commit, and an agent with a
        # shell can read its own path.
        self.tmp = Path(tempfile.mkdtemp(prefix="groundhog-run-"))
        self.tree = self.tmp / "repo"
        self.test_files = set(task["test_files"])
        from .validate import test_targets
        self.test_cmd = test_cmd.format(
            tests=test_targets(task.get("language", "python"), task["test_files"], test_cmd)
        )
        self.touched: list[str] = []
        self.stats = ToolStats()
        self.turn = 0
        from .toolsets import Toolset
        self.toolset = Toolset.load(None)
        self.known_tools = self.toolset.names

        if isolated:
            self._isolated_checkout()
        else:
            with WORKTREE_LOCK:
                git(repo, "worktree", "add", "--detach", "--quiet", str(self.tree), task["parent"])
            git(self.tree, "checkout", task["sha"], "--", *task["test_files"])
        # The instruction/config files under test (#79): Groundhog's setup, like the tests.
        self.overlay = overlay
        if overlay is not None:
            clash = [rel for rel in self.test_files if overlay.covers(rel)]
            if clash:
                raise ValueError(f"--files overlaps the task's tests: {', '.join(clash)}")
            overlay.apply(self.tree)
        if commit_tests:
            self._commit_tests()
        self.env = {"PYTHONPATH": ":".join(str(r) for r in source_roots(self.tree))}
        if task.get("language") == "javascript":
            link_node_modules(repo, self.tree)

        # An external agent has a shell and can rewrite anything, so tool-level
        # restrictions are not enough. Fingerprint the tests now and check them
        # afterwards: editing the test is failing the task, however it happened.
        self.test_fingerprint = self._fingerprint_tests()
        # The text handed over, to say how a test edit changed it (#78).
        self.test_originals = {rel: (self.tree / rel).read_bytes()
                               for rel in self.test_files if (self.tree / rel).is_file()}
        self.last_fail_to_pass_met = False
        self.last_renamed: list[str] = []

    def _isolated_checkout(self) -> None:
        """A repository holding the parent commit and nothing after it.

        A worktree shares the source repository's object store, so an agent
        with a shell can run `git log --all` or `git show <sha>` and read the
        answer. The built-in loop has no shell and cannot; external agents
        can. Fetching the parent alone, shallow and by URL, leaves no later
        commit, no remote and no link back to the source. The parent keeps its
        real SHA, so diffing against it works as it does in a worktree.
        """
        self.tree.mkdir()
        git(self.tree, "init", "--quiet")
        # upload-pack refuses to serve an unadvertised SHA unless told to;
        # -c reaches it through GIT_CONFIG_PARAMETERS.
        git(self.tree, "-c", "uploadpack.allowAnySHA1InWant=true", "fetch", "--quiet",
            "--depth", "1", "--no-tags", f"file://{self.repo.resolve()}", self.task["parent"])
        git(self.tree, "checkout", "--quiet", "--detach", self.task["parent"])
        git(self.tree, "update-ref", "-d", "FETCH_HEAD", check=False)
        for rel in self.task["test_files"]:
            target = self.tree / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(subprocess.run(
                ["git", "-C", str(self.repo), "show", f"{self.task['sha']}:{rel}"],
                capture_output=True, check=True).stdout)

    def _commit_tests(self) -> None:
        """Put the task's tests in a commit on top of the parent.

        By default they sit in the working tree as uncommitted changes, and an
        agent that tidies with `git checkout`, `git restore` or `git stash`
        throws them away: all three of Haiku 4.5's failures in the case study
        were that. Committed, they read as the repository's state, as they
        would after a teammate pushed failing tests. Diffs and changed files
        are taken against the parent with test files excluded, so grading
        is unchanged.
        """
        git(self.tree, "add", "--", *self.task["test_files"])
        if self.overlay is not None:
            # -A records the removal of a parent's own CLAUDE.md as well as additions.
            git(self.tree, "add", "-A", "--", *self.overlay.paths, check=False)
        git(self.tree, "-c", "user.name=groundhog", "-c", "user.email=groundhog@localhost",
            "-c", "commit.gpgsign=false",
            "commit", "--quiet", "--no-verify", "-m", "Add failing tests")

    def _fingerprint_tests(self) -> dict[str, str]:
        out = {}
        for rel in self.test_files:
            path = self.tree / rel
            if path.is_file():
                out[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
        return out

    def tests_were_modified(self) -> list[str]:
        """Test files whose contents changed since setup."""
        return [
            rel
            for rel, digest in self.test_fingerprint.items()
            if self._fingerprint_tests().get(rel) != digest
        ]

    def close(self) -> None:
        if not self.isolated:
            with WORKTREE_LOCK:
                git(self.repo, "worktree", "remove", "--force", str(self.tree), check=False)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _resolve(self, rel: str) -> Path | None:
        """Keep the model inside the worktree."""
        target = (self.tree / rel).resolve()
        if not str(target).startswith(str(self.tree.resolve())):
            return None
        return target

    def run_tests(self) -> tuple[bool, str]:
        result = run(wrap(self.test_cmd, self.task.get("env_cmd")),
                     self.tree, self.timeout, self.venv, self.env)
        return result.passed, result.output

    def score(self) -> tuple[bool, int, str]:
        """Grade the attempt: (solved, pass_to_pass broken, output).

        Solved means every FAIL_TO_PASS test now passes *and* every
        PASS_TO_PASS test still does. Without the second half, deleting the
        rest of the suite would read as a fix.
        """
        # Grade against whatever scope the task was validated at. A pass rate
        # measured at "file" scope and one at "full" scope are not comparable.
        language = self.task.get("language", "python")
        command = self.task.get("p2p_cmd") or self.test_cmd
        verbose = wrap(verbose_form(command, language), self.task.get("env_cmd"))
        budget = self.timeout * (3 if self.task.get("p2p_scope") == "full" else 1)
        result = run(verbose, self.tree, budget, self.venv, self.env)

        f2p = self.task.get("fail_to_pass") or []
        p2p = self.task.get("pass_to_pass") or []
        if not f2p:
            # Task validated before F2P was recorded; fall back to exit status.
            return result.passed, 0, result.output

        target_met, broken, renamed = grade(results_for(result.output, language), f2p, p2p)
        self.last_renamed = renamed
        self.last_fail_to_pass_met = target_met
        solved = target_met and not broken
        return solved, len(broken), result.output

    def use(self, toolset) -> None:
        """Present the tools through this toolset (#84); dispatch is unchanged."""
        self.toolset = toolset
        self.known_tools = toolset.names

    def call(self, name: str, args: dict) -> str:
        """Dispatch a tool call as the model made it. A bad argument is feedback, never a crash."""
        action, canonical, error = self.toolset.translate(name, args)
        if error is not None:
            result = error
        else:
            try:
                result = self._call(action, canonical)
            except Exception as exc:
                result = f"error: {type(exc).__name__}: {exc}"
        self.stats.record(name, result, self.turn, self.known_tools, action, args)
        return result

    def _call(self, name: str, args: dict) -> str:
        if name == "view":  # a directory lists, a file reads (Anthropic's editor tool)
            target = self._resolve(args.get("path") or ".")
            name = "list_files" if target is not None and target.is_dir() else "read_file"

        if name == "list_files":
            base = self._resolve(args.get("path") or ".")
            if base is None or not base.exists():
                return "error: no such directory"
            if not base.is_dir():
                return f"error: {args.get('path')} is a file, not a directory"
            names = sorted(p.name + ("/" if p.is_dir() else "") for p in base.iterdir())
            return "\n".join(names[:400]) or "(empty)"

        if name == "read_file":
            target = self._resolve(args.get("path", ""))
            if target is None or not target.is_file():
                return "error: no such file"
            data = target.read_text(errors="replace")
            if len(data) > MAX_FILE_BYTES:
                return data[:MAX_FILE_BYTES] + "\n... (truncated)"
            return data

        if name == "write_file":
            rel = args.get("path", "")
            if rel in self.test_files or "/tests/" in f"/{rel}" or rel.startswith("tests/"):
                return "error: test files are read-only for this task"
            target = self._resolve(rel)
            if target is None:
                return "error: path outside the repository"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(args.get("content", ""))
            if rel not in self.touched:
                self.touched.append(rel)
            return f"wrote {rel} ({len(args.get('content', ''))} bytes)"

        if name == "run_tests":
            passed, output = self.run_tests()
            return ("TESTS PASS\n\n" if passed else "TESTS FAIL\n\n") + tail(output, 40)

        return f"error: unknown tool {name}"


def spent_so_far(path: Path) -> float:
    """Cost already recorded in an output file, for resumed runs."""
    if not path.exists():
        return 0.0
    total = 0.0
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            total += json.loads(line).get("cost_usd") or 0.0
        except (json.JSONDecodeError, TypeError):
            continue
    return total


def already_done(path: Path) -> set[tuple[str, str, int]]:
    """(task_id, model, run_index) triples already recorded in an output file.

    Records are written and flushed as each attempt completes, so an
    interrupted run leaves everything finished up to that point. What was
    missing was any way to pick it back up -- which matters when a run is
    hours of paid API calls and a rate limit means starting over.
    """
    if not path.exists():
        return set()
    done: set[tuple[str, str, int]] = set()
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            done.add((row["task_id"], row["model"], int(row.get("run_index", 0))))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            continue  # a truncated final line is expected after a hard kill
    return done


def patch_dir(cfg: argparse.Namespace) -> Path | None:
    if getattr(cfg, "no_patches", False):
        return None
    return Path(getattr(cfg, "out", Path("results/results.jsonl"))).parent / "patches"


def changed_files(ws: "Workspace") -> list[str]:
    """Source files the agent modified, whether or not it committed them.

    Diffing against the task's parent commit rather than HEAD matters for
    external agents: aider auto-commits by default, and `git status` on a
    clean tree would report that such an agent did nothing.
    """
    committed = git(ws.tree, "diff", "--name-only", ws.task["parent"], check=False)
    pending = git(ws.tree, "status", "--porcelain", check=False)
    files: list[str] = []
    for rel in [*committed.splitlines(), *(l[3:] for l in pending.splitlines())]:
        rel = rel.strip()
        if not rel or rel in ws.test_files or rel in files or is_build_noise(rel):
            continue
        if ws.overlay is not None and ws.overlay.covers(rel):
            continue  # laid down by Groundhog (#79), not the agent
        files.append(rel)
    return files


NOISE_DIRS = ("__pycache__", ".pytest_cache", "node_modules", ".mypy_cache", ".ruff_cache")


def is_build_noise(rel: str) -> bool:
    """Running the tests writes caches into the tree; the agent did not."""
    parts = rel.strip("/").split("/")
    return (
        any(p in NOISE_DIRS for p in parts)
        or rel.endswith((".pyc", ".egg-info", ".egg-info/"))
    )


def save_transcript(text: str, record: Attempt, out_dir: Path | None) -> None:
    """Keep the agent's own event stream, gzipped beside its patch (#78)."""
    if not text or out_dir is None:
        return
    import gzip
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        safe_model = record.model.replace("/", "_").replace(":", "-")
        path = out_dir / f"{record.task_id}.{safe_model}.{record.run_index}.trace.jsonl.gz"
        path.write_bytes(gzip.compress(text.encode(), mtime=0))
        record.transcript_file = str(path)
    except OSError:
        pass  # a missing transcript must never fail an attempt


def save_patch(ws: "Workspace", record: Attempt, out_dir: Path) -> None:
    """Keep the diff. It is the only record of *how* an attempt failed.

    Where fail_to_pass_passed disagrees with solved, this file is the
    explanation -- and without it that comparison is uninspectable after the
    worktree is destroyed.
    """
    try:
        # -N marks untracked files intent-to-add so they appear in the diff
        # without staging their contents; "diff HEAD" then captures staged and
        # unstaged work alike. Plain "git diff" misses both, which silently
        # hides any agent that stages its edits or creates a new file.
        git(ws.tree, "add", "-A", "-N", check=False)
        # Exclude the task's test files: Groundhog checked those out itself as
        # part of setup, so leaving them in makes the patch look like the agent
        # edited the tests. Real test edits are caught by tests_were_modified().
        excludes = [
            ":(exclude)**/__pycache__/**", ":(exclude)*.pyc",
            ":(exclude).pytest_cache/**", ":(exclude)**/*.egg-info/**",
            *[f":(exclude){rel}" for rel in ws.test_files],
            # Config files under test (#79) were laid down by Groundhog, not the agent.
            *[f":(exclude){p}" for p in (ws.overlay.paths if ws.overlay is not None else [])],
            *[f":(exclude){p}/**" for p in (ws.overlay.paths if ws.overlay is not None else [])],
        ]
        # Against the parent commit, not HEAD: an agent that committed its
        # work would otherwise leave an empty diff and look idle.
        diff = git(ws.tree, "diff", ws.task["parent"], "--", ".", *excludes, check=False)
        if not diff.strip():
            return
        out_dir.mkdir(parents=True, exist_ok=True)
        safe_model = record.model.replace("/", "_").replace(":", "-")
        path = out_dir / f"{record.task_id}.{safe_model}.{record.run_index}.diff"
        path.write_text(diff)
        record.patch_file = str(path)

        human = out_dir / f"{record.task_id}.human.diff"
        if not human.exists():
            gold = git(ws.repo, "show", ws.task["sha"], "--", *ws.task["source_files"], check=False)
            if gold.strip():
                human.write_text(gold)
    except Exception:
        pass  # a missing patch must never fail an otherwise good attempt


def finish(record: Attempt, ws: "Workspace", started: float,
           out_dir: Path | None = None, solved_already: bool = False) -> None:
    """Grade an attempt and close its workspace.

    The single scoring path for every agent. It was two for a while -- this one
    and a copy inlined in the built-in loop -- and the copy silently drifted:
    the built-in loop never saved a patch and never recorded p2p_scope, because
    an edit that was supposed to add them did not match and nobody checked.
    One path means that cannot happen again.
    """
    try:
        record.p2p_scope = ws.task.get("p2p_scope", "file")
        record.manifest = ws.task.get("manifest", "")
        record.tools = asdict(ws.stats)
        record.files_touched = record.files_touched or ws.touched
        if out_dir is not None:
            save_patch(ws, record, out_dir)
        from . import behaviour
        record.extra_files = behaviour.extra_files(record.files_touched, ws.task)
        if ws.task.get("language", "python") == "python" and record.patch_file:
            record.unknown_imports = behaviour.unknown_imports(
                Path(record.patch_file).read_text(errors="replace"), ws.tree, ws.venv)
        elif ws.task.get("language", "python") == "python" and out_dir is not None:
            record.unknown_imports = []  # patches were kept and this attempt changed nothing
        solved, broken, _ = ws.score()
        record.solved = solved or solved_already
        record.broke_pass_to_pass = broken
        record.renamed_tests = ws.last_renamed
        record.fail_to_pass_passed = ws.last_fail_to_pass_met
        tampered = ws.tests_were_modified()
        if tampered:
            record.weakened_tests = behaviour.weakening(ws.test_originals, ws.tree)
            record.tampered_with_tests = True
            record.solved = False
            record.error = f"modified test files: {', '.join(tampered[:3])}"
    except Exception as exc:
        record.error = record.error or f"scoring failed: {type(exc).__name__}: {exc}"[:200]
    finally:
        ws.close()
        record.seconds = round(time.monotonic() - started, 1)


def attempt(repo: Path, task: dict, model: str, cfg: argparse.Namespace, run_index: int = 0) -> Attempt:
    record = Attempt(repo=repo.name, task_id=task["sha"][:12], subject=task["subject"], model=model, run_index=run_index)
    from .mine import difficulty
    record.difficulty = task.get("difficulty") or difficulty(task)
    from .toolsets import Toolset
    toolset = getattr(cfg, "toolset_obj", None) or Toolset.load(None)
    system = getattr(cfg, "system_prompt_text", None) or system_for(toolset)
    record.prompt_hash = hashlib.sha256(system.encode()).hexdigest()[:12]
    started = time.monotonic()
    solved = False
    # An external agent has a shell, and a worktree would show it the fix.
    overlay = getattr(cfg, "overlay_files", None)
    ws = Workspace(repo, task, cfg.venv, cfg.test_cmd, cfg.timeout,
                   isolated=bool(getattr(cfg, "agent_cmd", None)),
                   commit_tests=bool(getattr(cfg, "commit_tests", True)), overlay=overlay)
    record.overlay = overlay.hash if overlay is not None else ""
    record.tests_committed = bool(getattr(cfg, "commit_tests", True))

    if getattr(cfg, "agent_cmd", None):
        record.agent = getattr(cfg, "agent", None) or "external"
        try:
            _, failure = ws.run_tests()
            # Keep the answer out of reach: the clone, the cache, the task file
            # and earlier attempts' patches (#57).
            box = sandboxing.build(
                getattr(cfg, "sandbox", "auto"), repo=repo, cache=cache_root(),
                workspace=ws.tmp, venv=cfg.venv, tasks=getattr(cfg, "tasks", None),
                results=getattr(cfg, "out", None), patches=patch_dir(cfg),
                extra=getattr(cfg, "sandbox_deny", None) or [])
            record.sandbox = box.kind
            outcome = run_external(
                ws.tree,
                cfg.agent_cmd,
                build_prompt(task, failure, ws.test_cmd),
                ws.test_cmd,
                cfg.agent_timeout,
                cfg.venv,
                # The agent's own test runs must import the worktree, as grading does.
                extra_env=ws.env,
                sandbox=box,
            )
            record.error = outcome.error
            if outcome.trace is not None:
                record.trace = outcome.trace.as_dict()
                if outcome.trace.turns is not None:
                    record.turns = outcome.trace.turns
                save_transcript(outcome.transcript, record, patch_dir(cfg))
            if outcome.usage is not None:
                record.input_tokens = outcome.usage.total_input_tokens
                record.output_tokens = outcome.usage.output_tokens
                record.cache_read_tokens = outcome.usage.cache_read_tokens
                record.cost_usd = outcome.usage.cost_usd
                record.cost_source = "agent" if outcome.usage.cost_usd is not None else ""
            elif outcome.trace is not None and outcome.trace.token_usage:
                # Killed before its final report (#83): price what it streamed, as a lower bound.
                from .traces import partial_cost
                tu = outcome.trace.token_usage.values()
                record.input_tokens = sum(t["input"] + t["cache_write_1h"] + t["cache_write_5m"]
                                          + t["cache_read"] for t in tu)
                record.output_tokens = sum(t["output"] for t in tu)
                record.cache_read_tokens = sum(t["cache_read"] for t in tu)
                record.cost_usd = partial_cost(outcome.trace)
                record.cost_source = "partial" if record.cost_usd is not None else ""
            record.files_touched = changed_files(ws)
        except Exception as exc:
            record.error = f"{type(exc).__name__}: {exc}"[:200]
        finally:
            finish(record, ws, started, patch_dir(cfg))
        return record

    try:
        _, failure = ws.run_tests()
        chat = connect(model, system)
        chat.say(
            f"Repository: {repo.name}\n"
            f"Tests that must pass: {', '.join(task['test_files'])}\n\n"
            f"Current failure:\n```\n{tail(failure, 60)}\n```\n\n"
            "Fix the source so these tests pass."
        )

        ws.use(toolset)
        record.toolset, record.toolset_hash = toolset.name, toolset.hash
        tools = toolset.schema()
        for turn in range(cfg.max_turns):
            record.turns = turn + 1
            ws.turn = turn + 1
            reply = chat.reply(tools)
            ws.stats.recovered_from_text += sum(
                1 for c in reply.tool_calls if c.id.startswith("text_")
            )

            if reply.done:
                # Never take "I'm finished" on trust -- check, and push back once
                # or twice if it isn't true. Without this we would be measuring
                # which model gives up most politely.
                solved, _, output = ws.score()
                if solved or record.nudges >= cfg.max_nudges:
                    break
                record.nudges += 1
                chat.say(
                    "The tests still fail. You have not finished.\n\n"
                    f"```\n{tail(output, 40)}\n```\n\n"
                    + (f"Call {toolset.mention('write_file')} to change the source -- you have not edited anything yet."
                       if not ws.touched
                       else f"Keep going: read the relevant source, then call {toolset.mention('write_file')} with a fix.")
                )
                continue

            chat.give_results(
                [(c.id, ws.call(c.name, c.args if isinstance(c.args, dict) else {})) for c in reply.tool_calls]
            )

        record.input_tokens = chat.usage.input_tokens
        record.output_tokens = chat.usage.output_tokens
        record.cost_usd = price_of(model, chat.usage)
        record.cost_source = "groundhog" if record.cost_usd is not None else ""
        record.files_touched = ws.touched
    except ProviderError as exc:
        record.error = str(exc)[:200]
    except Exception as exc:  # a crashed attempt is a failed attempt, not a crashed run
        record.error = f"{type(exc).__name__}: {exc}"[:200]
    finally:
        finish(record, ws, started, patch_dir(cfg), solved_already=solved)
    return record


def execute(cfg: argparse.Namespace, tasks: list[dict], models: list[str],
            done: set[tuple[str, str, int]], spent: float, fh) -> tuple[list[Attempt], float, int, set[str]]:
    """Run every planned attempt, --jobs at a time, writing each record as it lands.

    One writer, one lock, flushed per record, so --resume after a hard kill
    sees everything that finished. The spend ceiling is checked before each
    dispatch rather than after, so it is overshot by at most the attempts in
    flight, never by a whole batch.
    """
    planned = [
        (model, run_index, i, task)
        for model in models
        for run_index in range(cfg.repeats)
        for i, task in enumerate(tasks, 1)
        if (task["sha"][:12], model, run_index) not in done
    ]
    records: list[Attempt] = []
    unpriced: set[str] = set()
    skipped_for_budget = 0
    tally: dict[str, list[int]] = {m: [0, 0] for m in models}  # solved, attempted
    lock = threading.Lock()

    def label(model: str, run_index: int, i: int, task: dict) -> str:
        tag = f" r{run_index + 1}" if cfg.repeats > 1 else ""
        return f"{model:<32}{tag} [{i}/{len(tasks)}] {task['subject'][:34]}"

    def over_budget() -> bool:
        return cfg.max_spend is not None and spent >= cfg.max_spend

    def land(rec: Attempt) -> None:
        nonlocal spent
        with lock:
            records.append(rec)
            fh.write(json.dumps(asdict(rec)) + "\n")
            fh.flush()
            if rec.cost_usd is None:
                # A ceiling that silently never triggers is worse than none,
                # so say so rather than assuming zero.
                unpriced.add(rec.model)
            else:
                spent += rec.cost_usd
            tally[rec.model][0] += rec.solved
            tally[rec.model][1] += 1

    def mark(rec: Attempt) -> str:
        return "PASS" if rec.solved else ("ERROR" if rec.error else "fail")

    if cfg.jobs <= 1:
        current_model = None
        for model, run_index, i, task in planned:
            if model != current_model:
                if current_model is not None:
                    s_, a_ = tally[current_model]
                    print(f"{'':<32} -> {s_}/{a_}\n", file=sys.stderr)
                current_model = model
            print(f"{label(model, run_index, i, task):<88}", end="", flush=True, file=sys.stderr)
            if over_budget():
                skipped_for_budget += 1
                print("  SKIPPED (budget)", file=sys.stderr)
                continue
            rec = attempt(cfg.repo, task, model, cfg, run_index)
            land(rec)
            print(f"  {mark(rec):<5} {rec.seconds:>6.1f}s  {rec.error[:40]}", file=sys.stderr)
        if current_model is not None:
            s_, a_ = tally[current_model]
            print(f"{'':<32} -> {s_}/{a_}\n", file=sys.stderr)
        return records, spent, skipped_for_budget, unpriced

    # Parallel: keep --jobs attempts in flight; dispatch one more as each lands.
    queue = list(planned)
    in_flight: dict = {}
    with ThreadPoolExecutor(max_workers=cfg.jobs) as pool:
        while queue or in_flight:
            while queue and len(in_flight) < cfg.jobs:
                model, run_index, i, task = queue.pop(0)
                if over_budget():
                    skipped_for_budget += 1
                    continue
                future = pool.submit(attempt, cfg.repo, task, model, cfg, run_index)
                in_flight[future] = (model, run_index, i, task)
            if not in_flight:
                break
            finished, _ = wait(list(in_flight), return_when=FIRST_COMPLETED)
            for future in finished:
                model, run_index, i, task = in_flight.pop(future)
                try:
                    rec = future.result()
                except Exception as exc:  # attempt() catches its own; this is a harness bug
                    rec = Attempt(repo=cfg.repo.name, task_id=task["sha"][:12], subject=task["subject"],
                                  model=model, run_index=run_index,
                                  error=f"harness: {type(exc).__name__}: {exc}"[:200])
                land(rec)
                with lock:
                    print(f"{label(model, run_index, i, task):<88}  {mark(rec):<5} "
                          f"{rec.seconds:>6.1f}s  {rec.error[:40]}", file=sys.stderr)
    for model in models:
        s_, a_ = tally[model]
        print(f"{model:<32} -> {s_}/{a_}", file=sys.stderr)
    print(file=sys.stderr)
    return records, spent, skipped_for_budget, unpriced



def sample_tasks(tasks: list[dict], n: int, seed: int) -> list[dict]:
    """A reproducible random subset of n tasks.

    Seeded, and ordered by sha first so the same seed picks the same tasks
    whatever order the file happens to be in.
    """
    import random
    if n >= len(tasks):
        return list(tasks)
    return random.Random(seed).sample(sorted(tasks, key=lambda t: t["sha"]), n)

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", nargs="?", help="path or URL (optional with --pack)")
    ap.add_argument("--models", default="external",
                    help="comma separated, e.g. anthropic:claude-opus-5,ollama:qwen3:8b "
                         "(see --list-providers)")
    ap.add_argument("--list-providers", action="store_true",
                    help="print every provider prefix with its endpoint and key variable")
    ap.add_argument("--tasks", type=Path, default=Path("tasks/validated.jsonl"))
    packs.add_argument(ap)
    ap.add_argument("--out", type=Path, default=Path("results/results.jsonl"))
    ap.add_argument("--venv", type=Path, help="virtualenv to run tests inside (auto-built if omitted)")
    ap.add_argument("--no-auto-env", action="store_true")
    ap.add_argument("--test-cmd", default="python -m pytest {tests} -x -q")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--max-turns", type=int, default=25)
    ap.add_argument("--max-nudges", type=int, default=2, help="times to push back on a premature finish")
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--agent", help=(
        "run a known coding agent by name: claude-code, aider, codex, opencode, "
        "gemini, cursor, copilot, goose, amp (see --list-agents)"
    ))
    which.add_argument("--agent-cmd", help=(
        "run any external agent instead of the built-in loop. Placeholders: "
        "{prompt_file} {prompt} {repo} {test_cmd}. "
        "e.g. --agent-cmd \"aider --yes --message-file {prompt_file}\""
    ))
    ap.add_argument("--list-agents", action="store_true", help="print the preset table and exit")
    ap.add_argument("--agent-timeout", type=int, default=900, help="seconds an external agent may run")
    ap.add_argument("--sandbox", choices=sandboxing.MODES, default="auto",
                    help="run external agents where the source clone, cache, task file and "
                         "patches are unreadable: auto (if available), required, off")
    ap.add_argument("--sandbox-deny", type=Path, action="append", default=[], metavar="PATH",
                    help="another path the agent must not read, e.g. a second clone; repeatable")
    delivery = ap.add_mutually_exclusive_group()
    delivery.add_argument("--commit-tests", dest="commit_tests", action="store_true", default=True,
                          help="give the agent the task's tests as a commit on top of the parent "
                               "(the default since 0.3, #59)")
    delivery.add_argument("--uncommitted-tests", dest="commit_tests", action="store_false",
                          help="leave the task's tests as uncommitted changes, as before 0.3; "
                               "use it to reproduce earlier results")
    ap.add_argument("--overlay", type=Path, metavar="DIR",
                    help="lay these instruction/config files over each workspace (written by ab --files)")
    ap.add_argument("--no-patches", action="store_true", help="do not save each attempt's diff")
    ap.add_argument("--resume", action="store_true",
                    help="append to --out, skipping attempts already recorded there")
    ap.add_argument("--max-spend", type=float, default=None,
                    help="stop cleanly once cumulative cost would exceed this (USD)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--repeats", type=int, default=1,
                    help="attempts per task; >1 is required for any claim about a small effect")
    ap.add_argument("--jobs", type=int, default=1, metavar="N",
                    help="attempts to run concurrently; each has its own worktree")
    ap.add_argument("--sample", type=int, default=0, metavar="N",
                    help="a reproducible random subset of N tasks (see --seed)")
    ap.add_argument("--seed", type=int, default=0, help="seed for --sample; same seed, same tasks")
    ap.add_argument("--system-prompt", type=Path, metavar="FILE",
                    help="replace the built-in loop's system prompt; its hash is recorded per attempt")
    ap.add_argument("--toolset", metavar="NAME|FILE",
                    help="how the built-in loop's tools are named and described: a preset "
                         "(default, opaque, opaque-bare, claude-code-style, anthropic-editor-style) "
                         "or a JSON/TOML file; recorded per attempt (#84)")
    if "--list-agents" in sys.argv:
        print(describe_presets())
        return 0
    if "--list-providers" in sys.argv:
        from .models import describe_providers
        rows = describe_providers()
        width = max(len(r[0]) for r in rows) + 2
        for prefix, url, unlock in rows:
            print(f"{prefix:<{width}}{url:<62}{unlock}")
        return 0
    cfg = ap.parse_args()

    from .packs import resolve_cli
    resolve_cli(ap, cfg)
    cfg.overlay_files = None
    if cfg.overlay:
        from .overlay import Overlay, OverlayError
        try:
            cfg.overlay_files = Overlay.load(cfg.overlay)
        except (OSError, ValueError, KeyError) as exc:
            ap.error(f"--overlay {cfg.overlay}: {exc}")

    if cfg.agent:
        try:
            cfg.agent_cmd = preset(cfg.agent).command
        except AgentMissing as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if cfg.models == ap.get_default("models"):
            # Label the row by the agent, not the word "external".
            cfg.models = cfg.agent

    if cfg.agent_cmd and cfg.sandbox == "off":
        print(sandboxing.unsandboxed_warning("--sandbox off"), file=sys.stderr)
    elif cfg.agent_cmd and sandboxing.available() is None:
        if cfg.sandbox == "required":
            print("error: --sandbox required, but neither sandbox-exec (macOS) nor bwrap "
                  f"(Linux) is available. {sandboxing.install_hint()}.", file=sys.stderr)
            return 2
        print(sandboxing.unsandboxed_warning("none available on this machine"), file=sys.stderr)

    if cfg.venv is None and not cfg.no_auto_env:
        try:
            plan = detect(cfg.repo)
            if cfg.test_cmd == ap.get_default("test_cmd"):
                cfg.test_cmd = plan.test_cmd
            cfg.venv = ensure(cfg.repo, plan)
        except DetectionFailed as exc:
            print(f"\n{exc}\n", file=sys.stderr)
            return 1

    if not cfg.tasks.is_file():
        print(f"error: no task file at {cfg.tasks}; run mine and validate first, or pass --tasks",
              file=sys.stderr)
        return 2
    tasks = [json.loads(l) for l in cfg.tasks.read_text().splitlines() if l.strip()]
    if cfg.limit:
        tasks = tasks[: cfg.limit]
    if cfg.sample and cfg.sample < len(tasks):
        tasks = sample_tasks(tasks, cfg.sample, cfg.seed)
        print(f"sampled {cfg.sample} tasks with seed {cfg.seed}", file=sys.stderr)
    if cfg.system_prompt:
        if cfg.agent_cmd:
            print("--system-prompt only applies to the built-in loop, not --agent/--agent-cmd",
                  file=sys.stderr)
            return 2
        cfg.system_prompt_text = cfg.system_prompt.read_text()
    cfg.toolset_obj = None
    if cfg.toolset:
        if cfg.agent_cmd:
            print("--toolset only applies to the built-in loop; external agents bring their own tools",
                  file=sys.stderr)
            return 2
        from .toolsets import Toolset, ToolsetError
        try:
            cfg.toolset_obj = Toolset.load(cfg.toolset)
        except (OSError, ToolsetError) as exc:
            print(f"error: --toolset {cfg.toolset}: {exc}", file=sys.stderr)
            return 2
    models = [m.strip() for m in cfg.models.split(",") if m.strip()]
    if not tasks:
        print("no tasks -- run mine and validate first", file=sys.stderr)
        return 1

    total = len(models) * len(tasks) * cfg.repeats
    done = already_done(cfg.out) if cfg.resume else set()
    print(f"{len(models)} models x {len(tasks)} tasks x {cfg.repeats} repeats = {total} attempts",
          file=sys.stderr)
    if cfg.resume:
        planned = {
            (t["sha"][:12], m, r)
            for t in tasks for m in models for r in range(cfg.repeats)
        }
        skipping = len(planned & done)
        print(f"resuming: {skipping} already recorded, {total - skipping} to run",
              file=sys.stderr)
    print(file=sys.stderr)

    cfg.out.parent.mkdir(parents=True, exist_ok=True)
    spent = spent_so_far(cfg.out) if cfg.resume else 0.0
    if cfg.max_spend is not None and spent:
        print(f"budget: ${spent:.2f} already spent, ceiling ${cfg.max_spend:.2f}\n",
              file=sys.stderr)

    if cfg.jobs > 1 and any(m.startswith(("ollama:", "llamacpp:", "lmstudio:")) for m in models):
        print(f"note: --jobs {cfg.jobs} with a local model server; Ollama serialises requests "
              f"to one model, so this mostly overlaps test runs, not generation\n", file=sys.stderr)

    with cfg.out.open("a" if cfg.resume else "w") as fh:
        records, spent, skipped_for_budget, unpriced = execute(cfg, tasks, models, done, spent, fh)

    print(f"{len(records)} attempts -> {cfg.out}", file=sys.stderr)
    if cfg.max_spend is not None:
        print(f"spent ${spent:.2f} of ${cfg.max_spend:.2f}", file=sys.stderr)
    if skipped_for_budget:
        print(f"skipped {skipped_for_budget} attempts at the spend ceiling — "
              f"re-run with --resume and a higher --max-spend to continue",
              file=sys.stderr)
    if unpriced and cfg.max_spend is not None:
        print(f"WARNING: no pricing for {', '.join(sorted(unpriced))} — those "
              f"attempts did not count toward the ceiling. Set GROUNDHOG_PRICING.",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
