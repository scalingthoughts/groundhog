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

from . import costs, secondary
from .stats import detectable, diff_floor, mcnemar, noise, outcomes, paired_effect, tasks_for, wilson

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


RISKS = (
    ("broke_tests", "broke other tests", lambda r: (r.get("broke_pass_to_pass") or 0) > 0),
    ("edited_tests", "edited a test", lambda r: bool(r.get("tampered_with_tests"))),
)


def mixed_toolsets(records: list[dict]) -> str:
    """"" when the records share one toolset per model, else the toolsets found.

    Records without a toolset (external agents, and runs before #84) are the
    default set when they came from the built-in loop.
    """
    from .toolsets import Toolset
    default = Toolset.load(None).hash
    by_model: dict[str, set[str]] = {}
    for r in records:
        if r.get("agent", "builtin") != "builtin":
            continue
        by_model.setdefault(r.get("model", ""), set()).add(
            f"{r.get('toolset') or 'default'} {r.get('toolset_hash') or default}")
    for found in by_model.values():
        if len(found) > 1:
            return ", ".join(sorted(found))
    return ""


def risk_rows(a: list[dict], b: list[dict]) -> list[dict]:
    """Breakage and test edits per side: counts, Wilson intervals, and a paired test."""
    rows = []
    for key, what, pred in RISKS:
        ka, kb = sum(map(pred, a)), sum(map(pred, b))
        rows.append({"key": key, "what": what, "a": ka, "a_n": len(a), "b": kb, "b_n": len(b),
                     "a_ci": wilson(ka, len(a)), "b_ci": wilson(kb, len(b)),
                     "p_value": paired_effect(a, b, key=pred).p_value if (ka or kb) else 1.0})
    return rows


def power(a: list[dict], b: list[dict], effect) -> dict:
    """What this run could have detected (#73), for the verdict and the JSON.

    `detectable` is the smallest change, in solve-rate points, that this many
    tasks at these repeats find 80% of the time; `with_5_repeats` is the same
    with five attempts per task, when the run had repeats to estimate attempt
    luck from; `tasks_for_this_change` is how many tasks this run's own effect
    would need.
    """
    nz = noise(a, b)
    out = {"tasks": nz.tasks, "repeats": nz.repeats,
           "detectable": round(detectable(nz.tasks, nz.variance, nz.repeats), 4),
           "with_5_repeats": None, "tasks_for_this_change": None}
    if nz.within is not None and nz.repeats < 5:
        out["with_5_repeats"] = round(detectable(nz.tasks, nz.at(5), 5), 4)
    if effect.delta:
        out["tasks_for_this_change"] = tasks_for(
            effect.delta, max(nz.variance, diff_floor(effect.delta, nz.repeats)))
    return out


def power_lines(info: dict) -> list[str]:
    """The power note in words, for verdicts that did not find a clear difference."""
    pts = lambda x: f"{x * 100:.0f}"
    attempts = "attempt" if info["repeats"] == 1 else "attempts"
    lines = [f"With {info['tasks']} tasks × {info['repeats']} {attempts}, this run reliably detects only "
             f"changes of about {pts(info['detectable'])} points or more; smaller ones can hide in it."]
    if info["with_5_repeats"] is not None:
        lines.append(f"With --repeats 5 on the same tasks: about {pts(info['with_5_repeats'])} points.")
    elif info["repeats"] == 1:
        lines.append("ab --plan runs a small pilot and says how many tasks and repeats you'd need.")
    return lines


def effect_verdict(effect, label_a: str, label_b: str) -> str:
    """One line for the detailed report and the JSON: which way, and how sure."""
    return {
        "identical": "identical on every task — nothing to test",
        "better": f"{label_b} is better (p = {effect.p_value:.4f})",
        "worse": f"{label_a} is better (p = {effect.p_value:.4f})",
        "borderline": f"borderline (p = {effect.p_value:.3f}; the test and the interval disagree)",
        "unclear": f"no detectable difference (p = {effect.p_value:.3f})",
    }[effect.kind]


def plain_verdict(result, lost: list[tuple[str, str]], won: list[tuple[str, str]],
                  label_a: str, label_b: str, a: list[dict] | None = None,
                  b: list[dict] | None = None, min_effect: float | None = None) -> list[str]:
    """The answer in words, before any statistics: what got better, what got
    worse, by how much, whether that is more than luck, and which tasks to go
    and read."""
    n = result.shared_tasks
    if not n:
        return ["The two runs have no tasks in common, so there is nothing to compare."]
    effect = paired_effect(a, b) if a is not None and b is not None else None
    if effect and effect.repeats:
        lines = [f"{label_a} solved {effect.a_rate:.0%} of attempts, {label_b} {effect.b_rate:.0%}, "
                 f"on {n} tasks with repeats."]
    else:
        solved_a, solved_b = result.both + result.a_only, result.both + result.b_only
        lines = [f"{label_a} solved {solved_a}/{n}, {label_b} solved {solved_b}/{n}."]
    kind = effect.kind if effect else (
        "identical" if not lost and not won else
        ("worse" if result.b_rate < result.a_rate else "better") if result.significant else "unclear")
    p = effect.p_value if effect else result.p_value
    if kind == "identical":
        lines.append("They solved exactly the same tasks: no difference to find.")
    elif kind in ("better", "worse") and effect and effect.repeats:
        lines.append(f"{label_b} is clearly {kind} than {label_a}: its solve rate changed on "
                     f"{effect.differing} of {n} tasks (p = {p:.3f}).")
    elif kind in ("better", "worse"):
        lines.append(f"{label_b} is clearly {kind} than {label_a}: "
                     f"{len(lost)} task(s) got worse, {len(won)} got better (p = {p:.3f}).")
    elif kind == "borderline":
        lines.append(f"Borderline: the paired test gives p = {p:.3f}, but the interval below "
                     f"{'excludes' if effect.excludes_zero else 'includes'} no change. Treat it as a hint, "
                     f"not a finding; more tasks or --repeats would settle it.")
    elif effect and effect.repeats:
        lines.append(f"No clear difference: the solve rate changed on {effect.differing} of {n} tasks, "
                     f"which can't be told apart from luck. More tasks or --repeats would settle it.")
    else:
        lines.append(f"No clear difference: {len(lost)} task(s) got worse and {len(won)} got better, "
                     f"which {n} tasks can't tell apart from luck. More tasks or --repeats would settle it.")
    if effect and effect.differing:
        lines.append(effect.describe(label_a, label_b))
    if effect and kind in ("unclear", "borderline", "identical"):
        lines.extend(power_lines(power(a, b, effect)))
    if effect and a is not None and b is not None:
        shared = set(outcomes(a)) & set(outcomes(b))
        ca = costs.summarise([r for r in a if r["task_id"] in shared])
        cb = costs.summarise([r for r in b if r["task_id"] in shared])
        lines.append(costs.cost_line(effect, ca, cb, label_a, label_b, min_effect))
        lines.extend(secondary.verdict_lines(secondary.rows(a, b), label_a, label_b))
    if a is not None and b is not None:
        for row in risk_rows(a, b):
            if row["a"] or row["b"]:
                lines.append(f"Attempts that {row['what']}: {label_a} {row['a']}/{row['a_n']}, "
                             f"{label_b} {row['b']}/{row['b_n']} (paired p = {row['p_value']:.2f}).")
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
    ap.add_argument("--min-effect", type=float, default=10.0, metavar="POINTS",
                    help="the smallest quality drop that matters to you; a cheaper side is called "
                         "'at most this much worse' only if the interval rules out a larger drop")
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

    # One side, one toolset (#84): pooling attempts made under different tool
    # names would average two conditions into one and call it a measurement.
    for path, side in ((cfg.baseline, a), (cfg.current, b)):
        mixed = mixed_toolsets(side)
        if mixed:
            print(f"error: {path} mixes attempts made under different toolsets ({mixed}). "
                  f"Split them, or pass --model to compare one model's records.", file=sys.stderr)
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

    effect = paired_effect(a, b)
    if effect.repeats:
        print(f"\n{BOLD}PAIRED TEST (exact sign-flip test on per-task solve rates){RESET}")
        print(f"  {cfg.label_a}: {effect.a_rate:.0%} of attempts, {cfg.label_b}: {effect.b_rate:.0%}; "
              f"{effect.differing} of {effect.tasks} tasks differ")
        print(f"  {DIM}(the pass rates above are majority votes per task){RESET}")
    else:
        print(f"\n{BOLD}PAIRED TEST (McNemar, exact){RESET}")
        print(f"  solved by {cfg.label_a} only:  {result.a_only}")
        print(f"  solved by {cfg.label_b} only:  {result.b_only}")
        print(f"  solved by both:  {result.both}    neither: {result.neither}")
    print(f"\n  {BOLD}{effect_verdict(effect, cfg.label_a, cfg.label_b)}{RESET}")
    if effect.differing:
        print(f"  {effect.describe(cfg.label_a, cfg.label_b)}")
        how = ("Newcombe's paired score interval" if effect.method == "newcombe"
               else "a bootstrap over tasks that keeps each task's repeats together")
        print(f"  {DIM}Interval: {how}.{RESET}")

    # With repeats the sign-flip line above already says how many tasks differ,
    # and the power lines below say what the run could see; the majority-vote
    # count would contradict the first.
    note = None if effect.repeats else result.power_note()
    if note:
        print(f"\n  {DIM}{note}{RESET}")
    reach = power(a, b, effect)
    if effect.kind not in ("better", "worse"):
        for line in power_lines(reach):
            print(f"  {DIM}{line}{RESET}")
        if reach["tasks_for_this_change"]:
            print(f"  {DIM}To detect a change this size ({effect.delta * 100:+.0f} points) at "
                  f"{reach['repeats']} attempt(s) per task you'd need about "
                  f"{reach['tasks_for_this_change']} tasks; you have {effect.tasks}.{RESET}")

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
    risks = risk_rows(a_shared, b_shared)
    for row in risks:
        if row["a"] or row["b"]:
            ci = lambda lo_hi: f"{lo_hi[0]:.0%}–{lo_hi[1]:.0%}"
            print(f"{DIM}  {row['what']}: {cfg.label_a} {row['a']}/{row['a_n']} ({ci(row['a_ci'])}), "
                  f"{cfg.label_b} {row['b']}/{row['b_n']} ({ci(row['b_ci'])}), paired p = {row['p_value']:.2f}{RESET}")
    if ba["median_calls"] is None and bb["median_calls"] is None:
        print(f"{DIM}  Tool-call figures here are the built-in loop's; an external agent's appear under "
              f"BEHAVIOUR when it streams its events (the claude-code preset does).{RESET}")

    cost_a, cost_b = costs.summarise(a_shared), costs.summarise(b_shared)
    print(f"\n{BOLD}COST AND TIME{RESET}  {DIM}shared tasks only{RESET}")
    print(f"{BOLD}{'':<26}{cfg.label_a:>12}{cfg.label_b:>12}{RESET}")
    for line in costs.table(cost_a, cost_b, cfg.label_a, cfg.label_b):
        print(line)
    cost_verdict = costs.cost_line(effect, cost_a, cost_b, cfg.label_a, cfg.label_b, cfg.min_effect / 100)
    print(f"  {cost_verdict}")

    behaviour_rows = secondary.rows(a_shared, b_shared)
    print(f"\n{BOLD}BEHAVIOUR (secondary){RESET}  {DIM}paired over shared tasks; not part of the verdict{RESET}")
    for line in secondary.table(behaviour_rows, cfg.label_a, cfg.label_b):
        print(line)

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
        "p_value": round(effect.p_value, 5),
        "significant": effect.kind in ("better", "worse"),
        "verdict": effect_verdict(effect, cfg.label_a, cfg.label_b),
        "effect": effect.as_dict(),
        "power": reach,
        "cost": {"baseline": cost_a.as_dict(), "current": cost_b.as_dict(), "verdict": cost_verdict},
        "behaviour_secondary": secondary.as_json(behaviour_rows),
        "risks": {r["key"]: {"baseline": [r["a"], r["a_n"]], "current": [r["b"], r["b_n"]],
                             "p_value": round(r["p_value"], 5)} for r in risks},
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
    if cfg.fail_on_regression and effect.kind == "worse":
        print(f"\n{RED}FAIL: significant regression (p = {effect.p_value:.4f}, "
              f"95% interval {effect.low * 100:+.0f} to {effect.high * 100:+.0f} points){RESET}")
        status = 1
    print()
    return status


if __name__ == "__main__":
    raise SystemExit(main())
