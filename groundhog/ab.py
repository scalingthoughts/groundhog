#!/usr/bin/env python3
"""Check one change to your coding agent, in one command.

    groundhog ab ~/src/myrepo --agent claude-code \\
        --before "--model claude-sonnet-5" --after "--model claude-haiku-4-5"

Runs the same real tasks from your history with the agent as it is and as
you are about to change it, then says what got better, what got worse and
what broke. The tasks come from .groundhog/<repo>/tasks.jsonl if `bench`
already made them; otherwise they are mined and validated first.

The two setups take turns task by task, alternating which goes first, so
neither gets a quieter machine or a later hour. Run it again to resume.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

from .bench import count, step
from . import packs

BOLD, DIM, GREEN, RED, RESET = "\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[0m"


def say(msg: str = "") -> None:
    print(msg, file=sys.stderr)


def label_for(flags: str, fallback: str) -> str:
    """A short name for one side, from what differs: `--model X` names it X."""
    words = shlex.split(flags) if flags else []
    for i, word in enumerate(words):
        if word in ("--model", "-m") and i + 1 < len(words):
            return clean(words[i + 1])
        if word.startswith("--model="):
            return clean(word.split("=", 1)[1])
    return fallback


def clean(label: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", label).strip("-") or "arm"


def arm_commands(cfg: argparse.Namespace) -> tuple[str, str]:
    """The full agent command for each side."""
    if cfg.before_cmd and cfg.after_cmd:
        return cfg.before_cmd, cfg.after_cmd
    if cfg.agent:
        from .agents import preset
        base = preset(cfg.agent).command
    elif cfg.agent_cmd:
        base = cfg.agent_cmd
    else:
        raise SystemExit("ab needs --agent or --agent-cmd (with --before/--after), "
                         "or both --before-cmd and --after-cmd")
    before = cfg.before_cmd or f"{base} {cfg.before or ''}".strip()
    after = cfg.after_cmd or f"{base} {cfg.after or ''}".strip()
    return before, after


def order(index: int, a: str, b: str) -> tuple[str, str]:
    """Which side goes first on the index-th task: alternate."""
    return (a, b) if index % 2 == 0 else (b, a)


def outcome(path: Path, task_id: str, label: str) -> dict | None:
    if not path.exists():
        return None
    for line in path.read_text().splitlines():
        if line.strip():
            record = json.loads(line)
            if record["task_id"] == task_id and record["model"] == label:
                return record
    return None


def task_set_hash(tasks: list[dict]) -> str:
    """The same identity validate records: sha256 of the sorted fix SHAs, 16 hex characters."""
    import hashlib
    return hashlib.sha256("\n".join(sorted(t["sha"] for t in tasks)).encode()).hexdigest()[:16]


SETUP_KEYS = ("task_set", "commit_tests", "sandbox")


def setup_mismatch(path: Path, new: dict) -> str:
    """Why results already at path can't be pooled with a run of `new`, or "" if they can."""
    if not path.exists():
        return ""
    try:
        old = json.loads(path.read_text())
    except json.JSONDecodeError:
        return f"{path.name} is unreadable"
    if "task_set" not in old:
        return "it predates task-set tracking (groundhog < 0.3)"
    for key in SETUP_KEYS:
        if old.get(key) != new.get(key):
            return f"{key} was {old.get(key)!r}, now {new.get(key)!r}"
    labels = [k for k in new if k not in SETUP_KEYS and k != "tasks"]
    for label in labels:
        if label in old and old[label] != new[label]:
            return f"the {label!r} command was {old[label]!r}, now {new[label]!r}"
    return ""


def mark(record: dict | None, colour: bool) -> str:
    g, r, d, x = (GREEN, RED, DIM, RESET) if colour else ("", "", "", "")
    if record is None:
        return f"{d}{'-':<6}{x}"
    return f"{g}{'solved':<6}{x}" if record["solved"] else f"{r}{'failed':<6}{x}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", nargs="?", help="path or URL (optional with --pack)")
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--agent", help="a preset external agent, e.g. claude-code")
    which.add_argument("--agent-cmd", help="any agent command; --before/--after are appended to it")
    ap.add_argument("--before", default="", help="flags added to the agent command for the current setup")
    ap.add_argument("--after", default="", help="flags added to the agent command for the changed setup")
    ap.add_argument("--before-cmd", help="the whole command for the current setup, instead of --before")
    ap.add_argument("--after-cmd", help="the whole command for the changed setup, instead of --after")
    ap.add_argument("--labels", help="names for the two setups, e.g. sonnet,haiku")
    ap.add_argument("--limit", type=int, default=0, help="use only the first N tasks (0 for all)")
    ap.add_argument("--repeats", type=int, default=1, help="attempts per task per setup")
    ap.add_argument("--since", default="12 months ago", help="how far back to mine, if there are no tasks yet")
    ap.add_argument("--stability", type=int, default=2)
    ap.add_argument("--min-difficulty", choices=("easy", "medium", "hard"), default="easy",
                    help="when building tasks, keep only ones at least this hard")
    ap.add_argument("--timeout", type=int, default=300, help="seconds for each test run")
    ap.add_argument("--agent-timeout", type=int, default=900, help="seconds the agent may run per task")
    ap.add_argument("--sandbox", choices=("auto", "required", "off"), default="auto")
    ap.add_argument("--sandbox-deny", type=Path, action="append", default=[], metavar="PATH")
    delivery = ap.add_mutually_exclusive_group()
    delivery.add_argument("--commit-tests", dest="commit_tests", action="store_true", default=True,
                          help="give the agent the task's tests as a commit (the default, #59)")
    delivery.add_argument("--uncommitted-tests", dest="commit_tests", action="store_false",
                          help="leave the tests uncommitted, as before 0.3")
    ap.add_argument("--tasks", type=Path, help="default .groundhog/<repo>/tasks.jsonl")
    packs.add_argument(ap)
    ap.add_argument("--out-dir", type=Path,
                    help="default .groundhog/<repo>/ab/<task set>/<before>-vs-<after>/")
    ap.add_argument("--fresh", action="store_true",
                    help="discard earlier results for these labels and task set, instead of resuming")
    ap.add_argument("--fail-on-regression", action="store_true",
                    help="exit 1 if the changed setup is clearly worse (for CI)")
    ap.add_argument("--no-color", action="store_true")
    cfg = ap.parse_args()
    pack = packs.resolve_cli(ap, cfg)

    import os
    colour = not cfg.no_color and sys.stderr.isatty() and not os.environ.get("NO_COLOR")
    b, d, x = (BOLD, DIM, RESET) if colour else ("", "", "")

    before_cmd, after_cmd = arm_commands(cfg)
    if before_cmd == after_cmd:
        say("the two setups are identical; pass different --before and --after")
        return 2
    if cfg.labels:
        parts = [clean(p) for p in cfg.labels.split(",")]
        if len(parts) != 2:
            say("--labels takes two names, e.g. --labels sonnet,haiku")
            return 2
        a, z = parts
    else:
        a, z = label_for(cfg.before, "before"), label_for(cfg.after, "after")
    if a == z:
        a, z = f"{a}-before", f"{z}-after"

    home = Path(".groundhog") / cfg.repo.name
    tasks_path = cfg.tasks or home / "tasks.jsonl"
    py = [sys.executable, "-m", "groundhog"]

    if not count(tasks_path):
        home.mkdir(parents=True, exist_ok=True)
        candidates = home / "candidates.jsonl"
        say(f"{b}No tasks yet for {cfg.repo.name}; building them from its history first.{x}")
        code = step("1. Find commits that changed code and tests together",
                    [*py, "mine", str(cfg.repo), "--since", cfg.since, "--out", str(candidates),
                     "--min-difficulty", cfg.min_difficulty], colour)
        if code or not count(candidates):
            say('\nnothing to validate. Try a wider window: --since "3 years ago"')
            return code or 1
        code = step("2. Keep the ones whose tests fail without the fix and pass with it",
                    [*py, "validate", str(cfg.repo), "--candidates", str(candidates), "--out", str(tasks_path),
                     "--stability", str(cfg.stability), "--timeout", str(cfg.timeout)], colour)
        if code or not count(tasks_path):
            say("\nno task survived validation; see the reasons above")
            return code or 1

    tasks = [json.loads(l) for l in tasks_path.read_text().splitlines() if l.strip()]
    # Hashed before --limit, so growing --limit resumes into the same results (#76).
    set_hash = task_set_hash(tasks)
    if cfg.limit:
        tasks = tasks[: cfg.limit]

    task_set = f"pack-{pack.name}-{pack.version}" if pack else f"tasks-{set_hash}"
    out = cfg.out_dir or home / "ab" / task_set / f"{a}-vs-{z}"
    setup = {a: before_cmd, z: after_cmd, "tasks": str(tasks_path), "task_set": set_hash,
             "commit_tests": cfg.commit_tests, "sandbox": cfg.sandbox}
    if cfg.fresh and out.exists():
        import shutil
        shutil.rmtree(out)
    problem = setup_mismatch(out / "setups.json", setup)
    if problem:
        say(f"{out} holds results from a different setup: {problem}.\n"
            f"Pooling them would compare different things. Re-run with --fresh to start over, "
            f"or pass --labels or --out-dir to keep both.")
        return 2
    (out / "tasks").mkdir(parents=True, exist_ok=True)
    (out / "logs").mkdir(exist_ok=True)
    (out / "setups.json").write_text(json.dumps(setup, indent=2))
    selected = out / "selected-tasks.jsonl"
    selected.write_text("".join(json.dumps(t) + "\n" for t in tasks))
    results = {a: out / f"{a}.jsonl", z: out / f"{z}.jsonl"}
    commands = {a: before_cmd, z: after_cmd}

    width = max(len(a), len(z)) + 2
    say(f"\n{b}Same {len(tasks)} tasks, two setups{x}")
    say(f"  {a:<{width}}{d}{before_cmd}{x}")
    say(f"  {z:<{width}}{d}{after_cmd}{x}\n")

    common = ["--repeats", str(cfg.repeats), "--timeout", str(cfg.timeout),
              "--agent-timeout", str(cfg.agent_timeout), "--sandbox", cfg.sandbox, "--resume"]
    for path in cfg.sandbox_deny:
        common += ["--sandbox-deny", str(path)]
    if not cfg.commit_tests:
        common.append("--uncommitted-tests")

    # run's own warning would land in the per-arm logs; say it once, here.
    from . import sandbox as sandboxing
    if cfg.sandbox == "off":
        say(sandboxing.unsandboxed_warning("--sandbox off"))
    elif sandboxing.available() is None and cfg.sandbox == "auto":
        say(sandboxing.unsandboxed_warning("none available on this machine"))

    for index, task in enumerate(tasks):
        single = out / "tasks" / f"{task['sha'][:12]}.jsonl"
        single.write_text(json.dumps(task) + "\n")
        for label in order(index, a, z):
            log = out / "logs" / f"{label}.log"
            with log.open("a") as handle:
                code = subprocess.run(
                    [*py, "run", str(cfg.repo), "--tasks", str(single), "--out", str(results[label]),
                     "--models", label, "--agent-cmd", commands[label], *common],
                    stdin=subprocess.DEVNULL, stdout=handle, stderr=handle).returncode
            if code:
                say(f"\n{label} could not run; the end of {log}:")
                say("\n".join(log.read_text().splitlines()[-12:]))
                return code
        task_id = task["sha"][:12]
        say(f"  [{index + 1}/{len(tasks)}] {task['subject'][:44]:<46}"
            f"{a} {mark(outcome(results[a], task_id, a), colour)}  "
            f"{z} {mark(outcome(results[z], task_id, z), colour)}")

    from .compare import flips, load, plain_verdict
    from .stats import mcnemar
    # Only this run's tasks: an earlier, larger --limit leaves records for others.
    ids = {t["sha"][:12] for t in tasks}
    before_records = [r for r in load(results[a]) if r["task_id"] in ids]
    after_records = [r for r in load(results[z]) if r["task_id"] in ids]
    result = mcnemar(before_records, after_records)
    lost, won = flips(before_records, after_records)
    say(f"\n{b}Verdict{x}")
    for line in plain_verdict(result, lost, won, a, z, before_records, after_records):
        say(f"  {line}")

    compare_cmd = [*py, "compare", str(results[a]), str(results[z]), "--label-a", a, "--label-b", z,
                   "--json", str(out / "compare.json"), "--no-color", "--tasks", str(tasks_path),
                   "--only-tasks", str(selected)]
    if cfg.fail_on_regression:
        compare_cmd.append("--fail-on-regression")
    detail = subprocess.run(compare_cmd, capture_output=True, text=True)
    (out / "compare.txt").write_text(detail.stdout)
    say(f"\n{d}The numbers behind it: {out / 'compare.txt'}. Patches: {out / 'patches'}/{x}")
    return detail.returncode


if __name__ == "__main__":
    raise SystemExit(main())
