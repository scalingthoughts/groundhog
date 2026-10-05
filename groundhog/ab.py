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
    if getattr(cfg, "model", None):
        return f"built-in loop, {cfg.model}", f"built-in loop, {cfg.model}"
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
            # Each side has its own file. Built-in loop records carry the model's
            # name, not the side's label, so the task alone identifies them.
            if record["task_id"] == task_id:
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
        if label.endswith(" toolset") and old.get(label) != new[label]:
            return f"the toolset for {label[:-8]!r} changed (hash {old.get(label)!r}, now {new[label]!r})"
        if label.endswith(" files") and old.get(label) != new[label]:
            return f"the files for {label[:-6]!r} changed (hash {old.get(label)!r}, now {new[label]!r})"
        if label in old and old[label] != new[label]:
            return f"the {label!r} command was {old[label]!r}, now {new[label]!r}"
    return ""


def mark(record: dict | None, colour: bool) -> str:
    g, r, d, x = (GREEN, RED, DIM, RESET) if colour else ("", "", "", "")
    if record is None:
        return f"{d}{'-':<6}{x}"
    return f"{g}{'solved':<6}{x}" if record["solved"] else f"{r}{'failed':<6}{x}"


def plan_lines(before: list[dict], after: list[dict], a: str, z: str, available: int,
               min_effect: float, cfg: argparse.Namespace) -> list[str]:
    """What the pilot says the real run needs, in words and one table."""
    from statistics import median
    from .stats import detectable, diff_floor, noise, tasks_for
    nz = noise(before, after)
    if nz.tasks < 2:
        return ["\nThe pilot finished fewer than two tasks on both sides, so there is nothing to plan from."]
    records = before + after
    secs = median([r["seconds"] for r in records if r.get("seconds")] or [0.0])
    costs = [r["cost_usd"] for r in records if r.get("cost_usd") is not None]
    cost = median(costs) if costs else None
    after_rate = sum(r["solved"] for r in after) / len(after)
    pts = lambda v: f"{v * 100:.0f}"
    lines = [f"\nPlan, from a pilot of {nz.tasks} tasks × {nz.repeats} attempts per setup",
             f"  {a} solved {nz.before_rate:.0%} of pilot attempts, {z} {after_rate:.0%}."]
    tally: dict[tuple[str, str], list[bool]] = {}
    for r in records:
        tally.setdefault((r["model"], r["task_id"]), []).append(bool(r["solved"]))
    mixed = sum(1 for v in tally.values() if len(v) > 1 and 0 < sum(v) < len(v))
    lines.append(f"  Luck: on {mixed} of {len(tally)} task-and-setup pairs the attempts disagreed.")
    lines.append(f"\n  To detect a change of {pts(min_effect)} points (80% of the time, p < 0.05):")
    head = f"  {'repeats':>8}{'tasks needed':>14}{'attempts':>10}{'agent time':>12}"
    lines.append(head + (f"{'cost':>9}" if cost is not None else ""))
    best = None
    for r in (1, 2, 3, 5):
        var = max(nz.at(r), diff_floor(min_effect, r))
        need = tasks_for(min_effect, var)
        attempts = 2 * need * r
        hours = attempts * secs / 3600
        row = f"  {r:>8}{need:>14}{attempts:>10}{hours:>10.1f} h"
        if cost is not None:
            row += f"{'$' + format(attempts * cost, '.0f'):>9}"
        if need > available:
            row += f"   more than the {available} tasks you have"
        elif best is None or attempts < best[2]:
            best = (r, need, attempts)
        lines.append(row)
    lines.append(f"  {'':>8}{'':>14}{'':>10}  serial; --jobs divides it")
    if best:
        r, need, _ = best
        pick = "" if need >= available else f" --sample {need} --seed {cfg.seed}"
        lines.append(f"\n  Suggested: groundhog ab ... --repeats {r}{pick}")
    else:
        reach = detectable(available, nz.at(5), 5)
        lines.append(f"\n  Even 5 attempts on all {available} tasks only detects about {pts(reach)} points. "
                     f"Mine more tasks (a wider --since), or accept a larger --min-effect.")
    if nz.before_rate >= 1 - min_effect:
        lines.append(f"\n  {a} already solves {nz.before_rate:.0%}: there is little room above it, so this "
                     f"run can catch a regression but can't show an improvement of {pts(min_effect)} points.")
    lines.append(f"\n  A pilot of {nz.tasks} tasks gives rough numbers; --pilot-tasks 10 firms them up. "
                 f"The pilot's results stay in its own folder and don't count toward the real run.")
    return lines


# Exit codes, for CI (#75): a regression is 1 only with --fail-on-regression.
EXIT_OK, EXIT_REGRESSION, EXIT_ERROR = 0, 1, 2
SCHEMA = "groundhog.ab/1"


def flip_rows(before: list[dict], after: list[dict]) -> list[dict]:
    """Tasks whose majority outcome changed, with ids, for the JSON summary."""
    from .compare import why_failed
    from .stats import outcomes
    oa, ob = outcomes(before), outcomes(after)
    subject = {r["task_id"]: r.get("subject", r["task_id"]) for r in before + after}
    rows = []
    for t in sorted(set(oa) & set(ob)):
        if oa[t] == ob[t]:
            continue
        loser = after if oa[t] else before
        rows.append({"task_id": t, "subject": subject[t], "direction": "worse" if oa[t] else "better",
                     "reason": why_failed([r for r in loser if r["task_id"] == t])})
    return rows


def arm_summary(records: list[dict]) -> dict:
    sandboxes: dict[str, int] = {}
    for r in records:
        kind = r.get("sandbox") or "none"
        sandboxes[kind] = sandboxes.get(kind, 0) + 1
    return {"attempts": len(records), "solved": sum(1 for r in records if r.get("solved")),
            "tasks": len({r["task_id"] for r in records}), "sandbox": sandboxes,
            "tests_committed": all(r.get("tests_committed") for r in records) if records else None}


def write_summary(path: Path, **parts) -> None:
    """The one machine-readable result of an ab run (#75)."""
    from . import __version__
    a, z = parts["labels"]
    arms = {a: arm_summary(parts["before"]), z: arm_summary(parts["after"])}
    unsandboxed = sum(n for arm in arms.values() for kind, n in arm["sandbox"].items() if kind == "none")
    compare_json = parts["compare_json"]
    detail = json.loads(compare_json.read_text()) if compare_json.exists() else None
    summary = {
        "schema": SCHEMA,
        "groundhog_version": __version__,
        "status": {EXIT_OK: "ok", EXIT_REGRESSION: "regression"}.get(parts["exit_code"], "error"),
        "exit_code": parts["exit_code"],
        "fail_on_regression": parts["fail_on_regression"],
        "verdict": (detail or {}).get("effect", {}).get("kind"),
        "labels": {"before": a, "after": z},
        "commands": {a: parts["commands"][a], z: parts["commands"][z]},
        "files": parts["files"],
        "task_set": parts["task_set"],
        "arms": arms,
        "sandbox": {"mode": parts["sandbox"], "unsandboxed_attempts": unsandboxed,
                    "all_sandboxed": unsandboxed == 0 and bool(parts["before"] or parts["after"])},
        "flips": flip_rows(parts["before"], parts["after"]),
        "compare": detail,
        "out_dir": str(parts["out"]),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", nargs="?", help="path or URL (optional with --pack)")
    which = ap.add_mutually_exclusive_group()
    which.add_argument("--agent", help="a preset external agent, e.g. claude-code")
    which.add_argument("--agent-cmd", help="any agent command; --before/--after are appended to it")
    which.add_argument("--model", metavar="PROVIDER:MODEL",
                       help="Groundhog's built-in loop with this model, instead of an external agent; "
                            "the sides differ by --before-toolset/--after-toolset")
    ap.add_argument("--before", default="", help="flags added to the agent command for the current setup")
    ap.add_argument("--after", default="", help="flags added to the agent command for the changed setup")
    ap.add_argument("--before-cmd", help="the whole command for the current setup, instead of --before")
    ap.add_argument("--after-cmd", help="the whole command for the changed setup, instead of --after")
    ap.add_argument("--labels", help="names for the two setups, e.g. sonnet,haiku")
    files = ap.add_argument_group("instruction and config files (#79)")
    files.add_argument("--files", metavar="PATHS",
                       help="comma-separated paths under test, e.g. CLAUDE.md,.claude or AGENTS.md")
    files.add_argument("--before-files", metavar="REF|DIR", help="where the current setup's files come from")
    files.add_argument("--after-files", metavar="REF|DIR", help="where the changed setup's files come from")
    files.add_argument("--files-from", type=Path, metavar="REPO",
                       help="the git repository holding those refs (default: the repo under test)")
    files.add_argument("--files-policy", choices=("replace", "merge"), default="replace",
                       help="replace (default): remove each task's own copies of the paths first, so the "
                            "sides differ only in the files under test; merge: keep files a side doesn't provide")
    tools = ap.add_argument_group("built-in loop toolsets (#84)")
    tools.add_argument("--toolset", metavar="NAME|FILE", help="the toolset both sides use (default: default)")
    tools.add_argument("--before-toolset", metavar="NAME|FILE", help="the current setup's toolset")
    tools.add_argument("--after-toolset", metavar="NAME|FILE", help="the changed setup's toolset")
    ap.add_argument("--limit", type=int, default=0,
                    help="use only the first N tasks (0 for all); not random, see --sample")
    ap.add_argument("--sample", type=int, default=0, metavar="N",
                    help="a reproducible random subset of N tasks (see --seed)")
    ap.add_argument("--seed", type=int, default=0, help="seed for --sample and the --plan pilot")
    ap.add_argument("--repeats", type=int, default=1, help="attempts per task per setup")
    ap.add_argument("--plan", action="store_true",
                    help="run a small pilot, then say how many tasks and repeats the real run needs")
    ap.add_argument("--pilot-tasks", type=int, default=6, help="tasks in the --plan pilot")
    ap.add_argument("--pilot-repeats", type=int, default=2, help="attempts per task per setup in the pilot")
    ap.add_argument("--min-effect", type=float, default=10.0, metavar="POINTS",
                    help="for --plan: the smallest change in solve rate, in points, worth detecting")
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
                    help="exit 1 if the changed setup is clearly worse (for CI); 2 always means it couldn't run")
    ap.add_argument("--json", type=Path, metavar="PATH",
                    help="write a machine-readable summary of the run (schema groundhog.ab/1)")
    ap.add_argument("--no-color", action="store_true")
    cfg = ap.parse_args()
    if cfg.limit and cfg.sample:
        ap.error("--limit and --sample pick tasks two different ways; use one")
    if cfg.plan and cfg.pilot_repeats < 2:
        ap.error("--pilot-repeats must be at least 2: the pilot measures how much attempts vary")
    if cfg.plan and not 0 < cfg.min_effect < 100:
        ap.error("--min-effect is in points, between 0 and 100")
    pack = packs.resolve_cli(ap, cfg)
    overlays = {}
    if cfg.files or cfg.before_files or cfg.after_files:
        if not (cfg.files and cfg.before_files and cfg.after_files):
            ap.error("--files, --before-files and --after-files go together")
        from .overlay import OverlayError, clean_paths, resolve
        try:
            paths = clean_paths(cfg.files)
            source = (cfg.files_from or cfg.repo).expanduser()
            overlays = {"before": resolve(cfg.before_files, paths, source, cfg.files_policy),
                        "after": resolve(cfg.after_files, paths, source, cfg.files_policy)}
        except OverlayError as exc:
            ap.error(str(exc))
        except subprocess.CalledProcessError as exc:
            ap.error(f"could not read the files from git: {exc}")

    import os
    colour = not cfg.no_color and sys.stderr.isatty() and not os.environ.get("NO_COLOR")
    b, d, x = (BOLD, DIM, RESET) if colour else ("", "", "")

    toolsets = {}
    if cfg.toolset or cfg.before_toolset or cfg.after_toolset:
        if not cfg.model:
            ap.error("toolsets are for the built-in loop: pass --model PROVIDER:MODEL")
        from .toolsets import Toolset, ToolsetError
        try:
            toolsets = {"before": Toolset.load(cfg.before_toolset or cfg.toolset),
                        "after": Toolset.load(cfg.after_toolset or cfg.toolset)}
        except (OSError, ToolsetError) as exc:
            ap.error(str(exc))
    elif cfg.model:
        from .toolsets import Toolset
        toolsets = {"before": Toolset.load(None), "after": Toolset.load(None)}
    before_cmd, after_cmd = arm_commands(cfg)
    same_files = not overlays or overlays["before"].hash == overlays["after"].hash
    same_tools = not toolsets or toolsets["before"].hash == toolsets["after"].hash
    if before_cmd == after_cmd and same_files and same_tools:
        say("the two setups are identical; pass different --before and --after"
            + (", or --before-files and --after-files that differ" if overlays else "")
            + (", or --before-toolset and --after-toolset that differ" if cfg.model else ""))
        return 2
    if cfg.labels:
        parts = [clean(p) for p in cfg.labels.split(",")]
        if len(parts) != 2:
            say("--labels takes two names, e.g. --labels sonnet,haiku")
            return 2
        a, z = parts
    elif toolsets and not same_tools and before_cmd == after_cmd:
        a, z = clean(toolsets["before"].name), clean(toolsets["after"].name)
    elif overlays and before_cmd == after_cmd:
        # Only the files differ: name each side after where its files came from.
        a = clean(Path(cfg.before_files).name if Path(cfg.before_files).is_dir() else cfg.before_files)
        z = clean(Path(cfg.after_files).name if Path(cfg.after_files).is_dir() else cfg.after_files)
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
            return EXIT_ERROR
        code = step("2. Keep the ones whose tests fail without the fix and pass with it",
                    [*py, "validate", str(cfg.repo), "--candidates", str(candidates), "--out", str(tasks_path),
                     "--stability", str(cfg.stability), "--timeout", str(cfg.timeout)], colour)
        if code or not count(tasks_path):
            say("\nno task survived validation; see the reasons above")
            return EXIT_ERROR

    tasks = [json.loads(l) for l in tasks_path.read_text().splitlines() if l.strip()]
    # Hashed before --limit, so growing --limit resumes into the same results (#76).
    set_hash = task_set_hash(tasks)
    if cfg.limit:
        tasks = tasks[: cfg.limit]
    elif cfg.sample and cfg.sample < len(tasks):
        from .run import sample_tasks
        tasks = sample_tasks(tasks, cfg.sample, cfg.seed)

    task_set = f"pack-{pack.name}-{pack.version}" if pack else f"tasks-{set_hash}"
    out = cfg.out_dir or home / "ab" / task_set / f"{a}-vs-{z}"
    setup = {a: before_cmd, z: after_cmd, "tasks": str(tasks_path), "task_set": set_hash,
             "commit_tests": cfg.commit_tests, "sandbox": cfg.sandbox}
    if overlays:
        setup[f"{a} files"] = overlays["before"].hash
        setup[f"{z} files"] = overlays["after"].hash
    if toolsets:
        setup[f"{a} toolset"] = toolsets["before"].hash
        setup[f"{z} toolset"] = toolsets["after"].hash
    stale = out / "plan" if cfg.plan else out
    if cfg.fresh and stale.exists():
        import shutil
        shutil.rmtree(stale)
    problem = setup_mismatch(out / "setups.json", setup)
    if problem:
        say(f"{out} holds results from a different setup: {problem}.\n"
            f"Pooling them would compare different things. Re-run with --fresh to start over, "
            f"or pass --labels or --out-dir to keep both.")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    (out / "setups.json").write_text(json.dumps(setup, indent=2))
    overlay_dirs = {}
    for label, side in ((a, "before"), (z, "after")):
        if overlays:
            overlay_dirs[label] = out / "overlays" / label
            overlays[side].write(overlay_dirs[label])
    available = len(tasks)
    repeats = cfg.repeats
    if cfg.plan:
        # The pilot keeps its own results, so it never mixes into the real run's.
        from .run import sample_tasks
        tasks = sample_tasks(tasks, cfg.pilot_tasks, cfg.seed)
        repeats = cfg.pilot_repeats
        out = out / "plan"
    (out / "tasks").mkdir(parents=True, exist_ok=True)
    (out / "logs").mkdir(exist_ok=True)
    selected = out / "selected-tasks.jsonl"
    selected.write_text("".join(json.dumps(t) + "\n" for t in tasks))
    results = {a: out / f"{a}.jsonl", z: out / f"{z}.jsonl"}
    commands = {a: before_cmd, z: after_cmd}

    width = max(len(a), len(z)) + 2
    if cfg.plan:
        say(f"\n{b}Pilot: {len(tasks)} of {available} tasks, {repeats} attempts each, two setups{x}")
    else:
        say(f"\n{b}Same {len(tasks)} tasks, two setups{x}")
    say(f"  {a:<{width}}{d}{before_cmd}{x}")
    say(f"  {z:<{width}}{d}{after_cmd}{x}" + ("" if overlays or toolsets else "\n"))
    if toolsets:
        for label, side in ((a, "before"), (z, "after")):
            t = toolsets[side]
            say(f"  {label:<{width}}{d}toolset {t.name} ({', '.join(sorted(t.names))}), hash {t.hash}{x}")
        if not overlays:
            say("")
    if overlays:
        for label, side in ((a, "before"), (z, "after")):
            o = overlays[side]
            say(f"  {label:<{width}}{d}{', '.join(o.paths)} from {o.source}: "
                f"{len(o.files)} file(s), hash {o.hash}{x}")
        say("")

    common = ["--repeats", str(repeats), "--timeout", str(cfg.timeout),
              "--agent-timeout", str(cfg.agent_timeout), "--sandbox", cfg.sandbox, "--resume"]
    for path in cfg.sandbox_deny:
        common += ["--sandbox-deny", str(path)]
    if not cfg.commit_tests:
        common.append("--uncommitted-tests")

    # run's own warning would land in the per-arm logs; say it once, here.
    from . import sandbox as sandboxing
    if cfg.model:
        pass  # the built-in loop has no shell; the sandbox is for external agents
    elif cfg.sandbox == "off":
        say(sandboxing.unsandboxed_warning("--sandbox off"))
    elif sandboxing.available() is None and cfg.sandbox == "auto":
        say(sandboxing.unsandboxed_warning("none available on this machine"))
    toolset_files = {}
    for label, side in ((a, "before"), (z, "after")):
        if toolsets:
            # Written into the results folder, so the run can be re-read exactly.
            toolset_files[label] = out / f"toolset-{label}.json"
            toolset_files[label].write_text(json.dumps(toolsets[side].spec, indent=2))

    for index, task in enumerate(tasks):
        single = out / "tasks" / f"{task['sha'][:12]}.jsonl"
        single.write_text(json.dumps(task) + "\n")
        for label in order(index, a, z):
            log = out / "logs" / f"{label}.log"
            with log.open("a") as handle:
                code = subprocess.run(
                    [*py, "run", str(cfg.repo), "--tasks", str(single), "--out", str(results[label]),
                     *(["--models", cfg.model, "--toolset", str(toolset_files[label])] if cfg.model
                       else ["--models", label, "--agent-cmd", commands[label]]), *common,
                     *(["--overlay", str(overlay_dirs[label])] if label in overlay_dirs else [])],
                    stdin=subprocess.DEVNULL, stdout=handle, stderr=handle).returncode
            if code:
                say(f"\n{label} could not run; the end of {log}:")
                say("\n".join(log.read_text().splitlines()[-12:]))
                return EXIT_ERROR
        task_id = task["sha"][:12]
        say(f"  [{index + 1}/{len(tasks)}] {task['subject'][:44]:<46}"
            f"{a} {mark(outcome(results[a], task_id, a), colour)}  "
            f"{z} {mark(outcome(results[z], task_id, z), colour)}")

    from .compare import flips, load, plain_verdict
    if cfg.plan:
        ids = {t["sha"][:12] for t in tasks}
        before_records = [r for r in load(results[a]) if r["task_id"] in ids]
        after_records = [r for r in load(results[z]) if r["task_id"] in ids]
        for line in plan_lines(before_records, after_records, a, z, available, cfg.min_effect / 100, cfg):
            say(line)
        return 0
    from .stats import mcnemar
    # Only this run's tasks: an earlier, larger --limit leaves records for others.
    ids = {t["sha"][:12] for t in tasks}
    before_records = [r for r in load(results[a]) if r["task_id"] in ids]
    after_records = [r for r in load(results[z]) if r["task_id"] in ids]
    result = mcnemar(before_records, after_records)
    lost, won = flips(before_records, after_records)
    say(f"\n{b}Verdict{x}")
    for line in plain_verdict(result, lost, won, a, z, before_records, after_records,
                              min_effect=cfg.min_effect / 100):
        say(f"  {line}")

    compare_cmd = [*py, "compare", str(results[a]), str(results[z]), "--label-a", a, "--label-b", z,
                   "--json", str(out / "compare.json"), "--no-color", "--tasks", str(tasks_path),
                   "--min-effect", str(cfg.min_effect),
                   "--only-tasks", str(selected)]
    if cfg.fail_on_regression:
        compare_cmd.append("--fail-on-regression")
    detail = subprocess.run(compare_cmd, capture_output=True, text=True)
    (out / "compare.txt").write_text(detail.stdout)
    say(f"\n{d}The numbers behind it: {out / 'compare.txt'}. Patches: {out / 'patches'}/{x}")
    # compare exits 1 only for --fail-on-regression; anything else non-zero means it failed.
    status = {0: EXIT_OK, 1: EXIT_REGRESSION}.get(detail.returncode, EXIT_ERROR)
    if status == EXIT_ERROR:
        say(f"compare failed: {detail.stderr.strip()[-500:]}")
    if cfg.json:
        write_summary(
            cfg.json, labels=(a, z), before=before_records, after=after_records, commands=commands,
            files={a: overlays["before"].hash, z: overlays["after"].hash} if overlays else None,
            task_set={"hash": set_hash, "source": str(tasks_path),
                      "pack": f"{pack.name}@{pack.version}" if pack else None, "tasks": len(tasks),
                      "selection": {"limit": cfg.limit, "sample": cfg.sample, "seed": cfg.seed}},
            sandbox=cfg.sandbox, compare_json=out / "compare.json", exit_code=status,
            fail_on_regression=cfg.fail_on_regression, out=out)
        say(f"{d}Summary for CI: {cfg.json}{x}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
