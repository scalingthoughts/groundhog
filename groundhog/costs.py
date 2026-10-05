"""Cost and time per arm, and the cost/quality line for ab and compare (#74).

Most changes to an agent trade money or time for quality: a bigger model, a
longer prompt, more tools. These summaries sit beside the quality verdict, so
the answer is "how much better, at what price", not only "how much better".

A run whose agent reports no spend has unknown cost, never zero: Claude Code
reports it with --output-format json (#47), the built-in loop prices its own
tokens, and other agents may report nothing.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass


@dataclass
class ArmCost:
    attempts: int
    solved: int
    priced: int                 # attempts with a known cost
    unpriced_timeouts: int      # unpriced because the agent was killed before reporting
    total_usd: float | None     # None unless every attempt has a cost
    median_seconds: float | None
    p90_seconds: float | None
    input_tokens: int | None
    output_tokens: int | None
    partial: int = 0            # priced from a killed agent's stream: the total is then a lower bound

    @property
    def per_solve(self) -> float | None:
        if self.total_usd is None or not self.solved:
            return None
        return self.total_usd / self.solved

    @property
    def lower_bound(self) -> bool:
        return self.partial > 0

    def as_dict(self) -> dict:
        r = lambda x, n=4: None if x is None else round(x, n)
        return {"attempts": self.attempts, "solved": self.solved, "priced_attempts": self.priced,
                "total_usd": r(self.total_usd), "usd_per_solve": r(self.per_solve),
                "partial_attempts": self.partial, "lower_bound": self.lower_bound,
                "median_seconds": r(self.median_seconds, 1), "p90_seconds": r(self.p90_seconds, 1),
                "input_tokens": self.input_tokens, "output_tokens": self.output_tokens}


def _quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    # Nearest rank: the value at or above the q-th share of attempts.
    return ordered[min(len(ordered) - 1, max(0, -(-int(q * 100) * len(ordered) // 100) - 1))]


def summarise(records: list[dict]) -> ArmCost:
    costs = [r.get("cost_usd") for r in records]
    known = [c for c in costs if c is not None]
    tokens = [r for r in records if r.get("input_tokens") or r.get("output_tokens")]
    seconds = [float(r.get("seconds") or 0.0) for r in records]
    return ArmCost(
        attempts=len(records),
        solved=sum(1 for r in records if r.get("solved")),
        priced=len(known),
        partial=sum(1 for r in records if r.get("cost_source") == "partial" and r.get("cost_usd") is not None),
        unpriced_timeouts=sum(1 for r in records if r.get("cost_usd") is None
                              and "timed out" in (r.get("error") or "")),
        # Partial coverage would understate the total, so it is unknown rather than low.
        # fsum: the same total on every Python (3.12's sum() compensates, 3.10's does not).
        total_usd=math.fsum(known) if records and len(known) == len(records) else None,
        median_seconds=statistics.median(seconds) if seconds else None,
        p90_seconds=_quantile(seconds, 0.9),
        input_tokens=sum(int(r.get("input_tokens") or 0) for r in tokens) if tokens else None,
        output_tokens=sum(int(r.get("output_tokens") or 0) for r in tokens) if tokens else None,
    )


def money(x: float | None, at_least: bool = False) -> str:
    if x is None:
        return "unknown"
    if at_least:
        return "≥" + money(x)
    return f"${x:.2f}" if x >= 0.095 or x == 0 else f"${x:.3f}"


def secs(x: float | None) -> str:
    return "unknown" if x is None else f"{x:.0f}s"


def cost_line(effect, a: ArmCost, b: ArmCost, label_a: str, label_b: str,
              min_effect: float | None = None) -> str:
    """One sentence putting quality and price together, without overclaiming.

    "As good" is never said. A null quality result is "no detectable
    difference", with its interval, because on a few dozen tasks that interval
    is wide enough to hide a real drop. Only when the interval's lower end
    rules out a drop of `min_effect` (ab's --min-effect) does the line say B
    is no more than that much worse: a non-inferiority claim at that margin.
    """
    unknown = [(label, arm) for label, arm in ((label_a, a), (label_b, b)) if arm.total_usd is None]
    if unknown:
        why = []
        for label, arm in unknown:
            missing = arm.attempts - arm.priced
            if arm.unpriced_timeouts == missing:
                why.append(f"{label}: {missing} of {arm.attempts} attempt(s) timed out before the agent "
                           f"reported its spend, and those are usually the most expensive")
            else:
                why.append(f"{label}: {missing} of {arm.attempts} attempt(s) have no reported spend "
                           f"(Claude Code reports it with --output-format json or stream-json)")
        return "Cost: unknown, not zero. " + "; ".join(why) + "."
    if a.per_solve is None or b.per_solve is None:
        nothing = label_a if a.per_solve is None else label_b
        return (f"Cost: {label_a} {money(a.total_usd)}, {label_b} {money(b.total_usd)} in total; "
                f"{nothing} solved nothing, so there is no cost per solve to compare.")
    price = price_phrase(a, b)
    per = f"({money(a.per_solve, a.lower_bound)} vs {money(b.per_solve, b.lower_bound)})"
    if price is None:
        n = a.partial + b.partial
        return (f"Cost per solve: {label_a} {money(a.per_solve, a.lower_bound)}, {label_b} "
                f"{money(b.per_solve, b.lower_bound)}. {n} timed-out attempt(s) were priced from what they "
                f"streamed, a lower bound, so which side is cheaper can't be told.")
    pts = lambda x: f"{x * 100:+.0f}"
    span = f"95% interval {pts(effect.low)} to {pts(effect.high)} points"
    if effect.kind == "better":
        return f"{label_b} solves more ({pts(effect.delta)} points, {span}) at {price} {per}."
    if effect.kind == "worse":
        return f"{label_b} solves less ({pts(effect.delta)} points, {span}) at {price} {per}."
    if effect.kind == "identical":
        return f"Same tasks solved; {label_b} at {price} {per}."
    if min_effect is not None and effect.low > -min_effect:
        return (f"{label_b} is at most {min_effect * 100:.0f} points worse ({span}) at {price} {per}.")
    return (f"No detectable quality difference ({span}); {label_b} at {price} {per}. "
            f"That interval is not evidence the two are equally good"
            + (f": it can't rule out a {min_effect * 100:.0f}-point drop." if min_effect is not None else "."))


def price_phrase(a: ArmCost, b: ArmCost) -> str | None:
    """B's cost per solve against A's, claiming only what lower bounds allow (#83).

    A side with timed-out attempts priced from their streams costs at least its
    figure, so B's ratio is a lower bound when B is partial and an upper bound
    when A is. None when the bounds leave the direction open.
    """
    ratio = b.per_solve / a.per_solve
    if not a.lower_bound and not b.lower_bound:
        return (f"{ratio:.1f}x the cost per solve" if ratio >= 1.1 else
                f"{(1 - ratio) * 100:.0f}% less per solve" if ratio <= 0.9 else
                "about the same cost per solve")
    if b.lower_bound and not a.lower_bound and ratio >= 1.1:
        return f"at least {ratio:.1f}x the cost per solve"
    if a.lower_bound and not b.lower_bound and ratio <= 0.9:
        return f"at least {(1 - ratio) * 100:.0f}% less per solve"
    return None


def table(a: ArmCost, b: ArmCost, label_a: str, label_b: str) -> list[str]:
    """Rows for compare's COST AND TIME block."""
    rows = [("total cost", money(a.total_usd, a.lower_bound), money(b.total_usd, b.lower_bound)),
            ("cost per solved task", money(a.per_solve, a.lower_bound), money(b.per_solve, b.lower_bound)),
            ("median time", secs(a.median_seconds), secs(b.median_seconds)),
            ("p90 time", secs(a.p90_seconds), secs(b.p90_seconds))]
    if a.input_tokens is not None or b.input_tokens is not None:
        fmt = lambda x: "unknown" if x is None else f"{x / 1e6:.2f}M"
        rows.append(("input tokens", fmt(a.input_tokens), fmt(b.input_tokens)))
        rows.append(("output tokens", fmt(a.output_tokens), fmt(b.output_tokens)))
    lines = [f"{name:<26}{x:>12}{y:>12}" for name, x, y in rows]
    if a.lower_bound or b.lower_bound:
        lines.append("  ≥: includes attempts killed by the timeout, priced from what they streamed (a lower bound).")
    return lines
