#!/usr/bin/env python3
"""Compare two Groundhog runs on the same task set.

This is the regression check: run before a change, run after, compare. It is
also how you run an ablation -- change one thing about the agent, hold the tasks
fixed, and see whether the difference survives a significance test.

Exits non-zero when a run has regressed, so it can gate CI.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from statistics import median

from .stats import mcnemar, outcomes, tasks_needed, wilson

BOLD, DIM, GREEN, RED, RESET = "\033[1m", "\033[2m", "\033[32m", "\033[31m", "\033[0m"


def load(path: Path, model: str | None = None) -> list[dict]:
    records = [json.loads(l) for l in path.read_text().splitlines() if l.strip()]
    if model:
        records = [r for r in records if r["model"] == model]
    return records


def task_ids(path: Path) -> set[str]:
    """The ids results use for the tasks in a task file: the fix SHA's first 12 characters."""
    return {json.loads(l)["sha"][:12] for l in path.read_text().splitlines() if l.strip()}


# (key, label, how to print it). Rates are shares of attempts; the rest are
# medians over attempts, so one runaway attempt does not move them.
BEHAVIOUR = [
    ("target_passed", "target tests passed", "pct"),
    ("broke_tests", "broke passing tests", "pct"),
    ("edited_tests", "edited a test", "pct"),
    ("errored", "harness error/timeout", "pct"),
    ("median_seconds", "median time", "secs"),
    ("median_files", "median files touched", "num"),
    ("median_calls", "median tool calls", "num"),
    ("tool_error_rate", "tool calls that errored", "pct"),
    ("median_first_edit", "median first-edit turn", "num"),
    ("from_text", "calls parsed from prose", "pct"),
]


def behaviour(records: list[dict]) -> dict[str, float | None]:
    """How the agent worked, not just whether it solved the task.

    A change in pass rate says that something moved; these say what. Tool-call
    figures exist only for the built-in loop -- an external agent's calls are
    invisible to the harness -- so they are None rather than a fake zero.
    """
    n = len(records)
    if not n:
        return {key: None for key, _, _ in BEHAVIOUR}

    def share(pred) -> float:
        return sum(1 for r in records if pred(r)) / n

    measured = [r["tools"] for r in records if (r.get("tools") or {}).get("calls")]
    calls = sum(t["calls"] for t in measured)
    first_edits = [t["first_edit_turn"] for t in measured if t.get("first_edit_turn") is not None]
    return {
        "target_passed": share(lambda r: r.get("fail_to_pass_passed")),
        "broke_tests": share(lambda r: (r.get("broke_pass_to_pass") or 0) > 0),
        "edited_tests": share(lambda r: r.get("tampered_with_tests")),
        # A test edit is recorded in `error` too; that is the agent failing, not the harness.
        "errored": share(lambda r: r.get("error") and not r.get("tampered_with_tests")),
        "median_seconds": median(r.get("seconds") or 0.0 for r in records),
        "median_files": median(len(r.get("files_touched") or []) for r in records),
        "median_calls": median(t["calls"] for t in measured) if measured else None,
        "tool_error_rate": sum(t.get("errors", 0) for t in measured) / calls if calls else None,
        "median_first_edit": median(first_edits) if first_edits else None,
        "from_text": sum(t.get("recovered_from_text", 0) for t in measured) / calls if calls else None,
    }


def why_failed(records: list[dict]) -> str:
    """The most telling reason a task's attempts failed, for the flip list."""
    def reason(r: dict) -> str | None:
        if r.get("tampered_with_tests"):
            return "edited a test"
        if "timed out" in (r.get("error") or ""):
            return "timed out"
        if (r.get("broke_pass_to_pass") or 0) > 0:
            target = "target passed" if r.get("fail_to_pass_passed") else "target failed"
            return f"{target}, broke {r['broke_pass_to_pass']} other test(s)"
        if r.get("error"):
            return f"error: {r['error'][:40]}"
        return None
    return next((why for why in map(reason, records) if why), "target tests still fail")


def flips(a: list[dict], b: list[dict]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Tasks the change broke, and tasks it fixed, each with the losing side's reason."""
    oa, ob = outcomes(a), outcomes(b)
    by_task = lambda rs, t: [r for r in rs if r["task_id"] == t]
    subject = {r["task_id"]: r.get("subject", r["task_id"]) for r in a + b}
    lost = [(subject[t], why_failed(by_task(b, t))) for t in sorted(set(oa) & set(ob)) if oa[t] and not ob[t]]
    won = [(subject[t], why_failed(by_task(a, t))) for t in sorted(set(oa) & set(ob)) if ob[t] and not oa[t]]
    return lost, won


def plain_verdict(result, lost: list[tuple[str, str]], won: list[tuple[str, str]],
                  label_a: str, label_b: str, a: list[dict] | None = None,
                  b: list[dict] | None = None) -> list[str]:
    """The answer in words, before any statistics: what got better, what got
    worse, whether that is more than luck, and which tasks to go and read."""
    n = result.shared_tasks
    if not n:
        return ["The two runs have no tasks in common, so there is nothing to compare."]
    solved_a, solved_b = result.both + result.a_only, result.both + result.b_only
    lines = [f"{label_a} solved {solved_a}/{n}, {label_b} solved {solved_b}/{n}."]
    if not lost and not won:
        lines.append("They solved exactly the same tasks: no difference to find.")
    elif result.significant:
        direction = "worse" if result.b_rate < result.a_rate else "better"
        lines.append(f"{label_b} is clearly {direction} than {label_a}: "
                     f"{len(lost)} task(s) got worse, {len(won)} got better (p = {result.p_value:.3f}).")
    else:
        lines.append(f"No clear difference: {len(lost)} task(s) got worse and {len(won)} got better, "
                     f"which {n} tasks can't tell apart from luck. More tasks or --repeats would settle it.")
    if a is not None and b is not None:
        ba, bb = behaviour(a), behaviour(b)
        for key, what in (("broke_tests", "broke other tests"), ("edited_tests", "edited a test")):
            if ba[key] or bb[key]:
                lines.append(f"Attempts that {what}: {label_a} {ba[key]:.0%}, {label_b} {bb[key]:.0%}.")
    tiers = by_difficulty(a or [], b or [])
    if len(tiers) >= 2:
        lines.append("By difficulty: " + "; ".join(
            f"{name} {label_a} {sa}/{n}, {label_b} {sb}/{n}" for name, n, sa, sb in tiers))
    for title, rows in ((f"Got worse with {label_b}:", lost), (f"Got better with {label_b}:", won)):
        if rows:
            lines.append(title)
            lines.extend(f"  {subject[:50]:<52}{why}" for subject, why in rows[:10])
            if len(rows) > 10:
                lines.append(f"  ... and {len(rows) - 10} more")
    return lines


def by_difficulty(a: list[dict], b: list[dict], tasks: dict[str, dict] | None = None) -> list[tuple[str, int, int, int]]:
    """(tier, shared tasks, solved by a, solved by b) for each tier present.

    The tier comes from each record (runs since difficulty tiers were added)
    or from the task file; tasks with neither are left out.
    """
    from .mine import TIERS, difficulty
    tier: dict[str, str] = {}
    for r in a + b:
        if r.get("difficulty"):
            tier[r["task_id"]] = r["difficulty"]
    for task_id, task in (tasks or {}).items():
        tier.setdefault(task_id, task.get("difficulty") or difficulty(task))
    oa, ob = outcomes(a), outcomes(b)
    rows = []
    for name in TIERS:
        ids = [t for t in set(oa) & set(ob) if tier.get(t) == name]
        if ids:
            rows.append((name, len(ids), sum(oa[t] for t in ids), sum(ob[t] for t in ids)))
    return rows


def fmt(value: float | None, kind: str) -> str:
    if value is None:
        return "-"
    return {"pct": f"{value:.0%}", "secs": f"{value:.0f}s"}.get(kind, f"{value:g}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("baseline", type=Path, help="results from before the change")
    ap.add_argument("current", type=Path, help="results from after the change")
    ap.add_argument("--model", help="restrict both sides to one model")
    ap.add_argument("--label-a", default="baseline")
    ap.add_argument("--label-b", default="current")
    ap.add_argument("--fail-under", type=float, default=None,
                    help="exit 1 if the current pass rate falls below this (0-1)")
    ap.add_argument("--fail-on-regression", action="store_true",
                    help="exit 1 if the current run is significantly worse")
    ap.add_argument("--json", type=Path)
    ap.add_argument("--tasks", type=Path, help="task file, for the difficulty breakdown on older results")
    ap.add_argument("--only-tasks", type=Path, metavar="FILE",
                    help="compare only the tasks in this task file, ignoring other records")
    ap.add_argument("--no-color", action="store_true", help="plain text; also honours NO_COLOR")
    cfg = ap.parse_args()
    if cfg.no_color or os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        global BOLD, DIM, GREEN, RED, RESET
        BOLD = DIM = GREEN = RED = RESET = ""

    for path in (cfg.baseline, cfg.current):
        if not path.exists():
            print(f"no results at {path}", file=sys.stderr)
            return 2

    a, b = load(cfg.baseline, cfg.model), load(cfg.current, cfg.model)
    if cfg.only_tasks:
        keep = task_ids(cfg.only_tasks)
        a, b = [r for r in a if r["task_id"] in keep], [r for r in b if r["task_id"] in keep]
    if not a or not b:
        print("one side has no matching records", file=sys.stderr)
        return 2

    stamps_a = {r.get("manifest", "") for r in a}
    stamps_b = {r.get("manifest", "") for r in b}
    if stamps_a and stamps_b and stamps_a != stamps_b and all(stamps_a | stamps_b):
        print(f"\n{RED}WARNING: these runs used different task sets "
              f"({', '.join(sorted(stamps_a))} vs {', '.join(sorted(stamps_b))}).{RESET}")
        print(f"{DIM}  Only shared task ids are compared, so the result below is "
              f"a smaller\n  comparison than it appears. Pin one task set and "
              f"re-run both arms.{RESET}")

    delivery_a = {bool(r.get("tests_committed", False)) for r in a}
    delivery_b = {bool(r.get("tests_committed", False)) for r in b}
    if delivery_a != delivery_b:
        def mode(s: set) -> str:
            return "mixed" if len(s) > 1 else ("committed" if True in s else "uncommitted")
        print(f"\n{RED}WARNING: these runs delivered the task's tests differently "
              f"({mode(delivery_a)} vs {mode(delivery_b)}).{RESET}")
        print(f"{DIM}  Agents that tidy with git checkout/restore/stash lose uncommitted tests, so\n"
              f"  the difference below may be the harness, not the agent (#59). Re-run the\n"
              f"  older arm without --uncommitted-tests, or the newer one with it.{RESET}")

    result = mcnemar(a, b)
    lo_a, hi_a = wilson(round(result.a_rate * result.shared_tasks), result.shared_tasks)
    lo_b, hi_b = wilson(round(result.b_rate * result.shared_tasks), result.shared_tasks)
    delta = result.b_rate - result.a_rate

    print(f"\n{BOLD}{'':<12}{'PASS RATE':>11}{'95% CI':>18}{RESET}")
    print(f"{cfg.label_a:<12}{result.a_rate:>10.0%}{f'{lo_a:.0%} – {hi_a:.0%}':>18}")
    print(f"{cfg.label_b:<12}{result.b_rate:>10.0%}{f'{lo_b:.0%} – {hi_b:.0%}':>18}")

    colour = GREEN if delta > 0 else (RED if delta < 0 else "")
    print(f"\n{colour}{'change':<12}{delta:>+10.0%}{RESET}   over {result.shared_tasks} shared tasks")

    print(f"\n{BOLD}PAIRED TEST (McNemar, exact){RESET}")
    print(f"  solved by {cfg.label_a} only:  {result.a_only}")
    print(f"  solved by {cfg.label_b} only:  {result.b_only}")
    print(f"  solved by both:  {result.both}    neither: {result.neither}")
    print(f"\n  {BOLD}{result.verdict(cfg.label_a, cfg.label_b)}{RESET}")

    note = result.power_note()
    if note:
        print(f"\n  {DIM}{note}{RESET}")
    if abs(delta) > 0 and not result.significant:
        need = tasks_needed(result.a_rate, abs(delta) or 0.05)
        if need:
            print(f"  {DIM}An unpaired study of this effect would need ~{need} tasks; "
                  f"you have {result.shared_tasks}.{RESET}")

    shared = set(outcomes(a)) & set(outcomes(b))
    a_shared = [r for r in a if r["task_id"] in shared]
    b_shared = [r for r in b if r["task_id"] in shared]
    ba, bb = behaviour(a_shared), behaviour(b_shared)
    print(f"\n{BOLD}HOW THEY WORKED{RESET}  {DIM}per attempt, shared tasks only{RESET}")
    print(f"{BOLD}{'':<26}{cfg.label_a:>12}{cfg.label_b:>12}{RESET}")
    for key, label, kind in BEHAVIOUR:
        if ba[key] is None and bb[key] is None:
            continue
        print(f"{label:<26}{fmt(ba[key], kind):>12}{fmt(bb[key], kind):>12}")
    if ba["median_calls"] is None and bb["median_calls"] is None:
        print(f"{DIM}  Tool-call figures are recorded by the built-in loop only; "
              f"external agents' calls are not visible to the harness.{RESET}")

    tasks = None
    if cfg.tasks and cfg.tasks.exists():
        tasks = {json.loads(l)["sha"][:12]: json.loads(l) for l in cfg.tasks.read_text().splitlines() if l.strip()}
    tiers = by_difficulty(a, b, tasks)
    if len(tiers) >= 2 or (tiers and tiers[0][0] != "easy"):
        print(f"\n{BOLD}BY DIFFICULTY{RESET}  {DIM}solved, per tier{RESET}")
        print(f"{BOLD}{'':<10}{'tasks':>7}{cfg.label_a:>14}{cfg.label_b:>14}{RESET}")
        for name, n, sa, sb in tiers:
            print(f"{name:<10}{n:>7}{f'{sa}/{n}':>14}{f'{sb}/{n}':>14}")

    lost, won = flips(a, b)
    for title, rows, colour in ((f"solved by {cfg.label_a}, not {cfg.label_b}", lost, RED),
                                (f"solved by {cfg.label_b}, not {cfg.label_a}", won, GREEN)):
        if not rows:
            continue
        print(f"\n{BOLD}{title}{RESET}  {DIM}(why the other side failed){RESET}")
        for subj, why in rows[:10]:
            print(f"  {colour}{subj[:44]:<46}{RESET}{DIM}{why}{RESET}")
        if len(rows) > 10:
            print(f"  {DIM}... and {len(rows) - 10} more{RESET}")

    payload = {
        "baseline_rate": round(result.a_rate, 4),
        "current_rate": round(result.b_rate, 4),
        "delta": round(delta, 4),
        "shared_tasks": result.shared_tasks,
        "p_value": round(result.p_value, 5),
        "significant": result.significant,
        "verdict": result.verdict(cfg.label_a, cfg.label_b),
        "behaviour": {"baseline": ba, "current": bb},
        "by_difficulty": [{"tier": t, "tasks": n, "baseline": sa, "current": sb} for t, n, sa, sb in tiers],
        "lost": [{"task": t, "why": w} for t, w in lost],
        "won": [{"task": t, "why": w} for t, w in won],
    }
    if cfg.json:
        cfg.json.parent.mkdir(parents=True, exist_ok=True)
        cfg.json.write_text(json.dumps(payload, indent=2))

    status = 0
    if cfg.fail_under is not None and result.b_rate < cfg.fail_under:
        print(f"\n{RED}FAIL: pass rate {result.b_rate:.0%} is below the floor of "
              f"{cfg.fail_under:.0%}{RESET}")
        status = 1
    if cfg.fail_on_regression and result.significant and result.b_rate < result.a_rate:
        print(f"\n{RED}FAIL: significant regression (p = {result.p_value:.4f}){RESET}")
        status = 1
    print()
    return status


if __name__ == "__main__":
    raise SystemExit(main())
