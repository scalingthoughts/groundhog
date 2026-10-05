#!/usr/bin/env python3
"""Statistics for comparing two Groundhog runs.

Benchmark results are routinely reported as bare percentages, which invites
reading a three-point difference on thirty tasks as a finding. These functions
exist so Groundhog can refuse to do that.

Stdlib only -- no scipy.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass


def wilson(successes: int, trials: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a proportion.

    Preferred over the normal approximation, which produces nonsense near 0 and
    1 -- exactly where benchmark results tend to live.
    """
    if trials == 0:
        return (0.0, 1.0)
    p = successes / trials
    d = 1 + z * z / trials
    centre = (p + z * z / (2 * trials)) / d
    spread = z * math.sqrt(p * (1 - p) / trials + z * z / (4 * trials * trials)) / d
    return (max(0.0, centre - spread), min(1.0, centre + spread))


def binomial_tail(k: int, n: int, p: float = 0.5) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


@dataclass
class Comparison:
    """A paired comparison between two conditions on the same tasks."""

    shared_tasks: int
    a_only: int      # solved by A, not B
    b_only: int      # solved by B, not A
    both: int
    neither: int
    p_value: float
    a_rate: float
    b_rate: float

    @property
    def discordant(self) -> int:
        return self.a_only + self.b_only

    @property
    def significant(self) -> bool:
        return self.p_value < 0.05

    def verdict(self, label_a: str = "A", label_b: str = "B") -> str:
        if self.discordant == 0:
            return "identical on every task — nothing to test"
        if self.significant:
            better = label_a if self.a_only > self.b_only else label_b
            return f"{better} is better (p = {self.p_value:.4f})"
        return f"no detectable difference (p = {self.p_value:.3f})"

    def power_note(self) -> str | None:
        """Warn when a null result is uninformative rather than reassuring."""
        if self.discordant == 0 or self.significant:
            return None
        if self.discordant < 10:
            return (
                f"Only {self.discordant} tasks differ between the conditions. "
                "That is too few to detect anything but a very large effect — "
                "treat a null result here as 'we do not know', not 'no difference'."
            )
        return None


def outcomes(records: list[dict], majority: bool = True) -> dict[str, bool]:
    """Collapse repeats into one outcome per task.

    With repeats, a task is counted as solved if the model solved it more often
    than not. Using "solved at least once" instead would reward variance, which
    is the wrong thing to reward in a reliability measurement.
    """
    tally: dict[str, list[int]] = defaultdict(list)
    for r in records:
        tally[r["task_id"]].append(bool(r["solved"]))
    if not majority:
        return {t: any(v) for t, v in tally.items()}
    return {t: sum(v) * 2 > len(v) for t, v in tally.items()}


def mcnemar(a: list[dict], b: list[dict]) -> Comparison:
    """Exact McNemar test on two runs over the same task set.

    Pairing on tasks removes task difficulty from the comparison, which is what
    makes a small task set usable at all. Only the tasks where the two
    conditions disagree carry information.
    """
    oa, ob = outcomes(a), outcomes(b)
    shared = sorted(set(oa) & set(ob))

    a_only = sum(1 for t in shared if oa[t] and not ob[t])
    b_only = sum(1 for t in shared if ob[t] and not oa[t])
    both = sum(1 for t in shared if oa[t] and ob[t])
    neither = len(shared) - a_only - b_only - both

    n = a_only + b_only
    if n == 0:
        p = 1.0
    else:
        p = min(1.0, 2 * binomial_tail(min(a_only, b_only), n))

    return Comparison(
        shared_tasks=len(shared),
        a_only=a_only,
        b_only=b_only,
        both=both,
        neither=neither,
        p_value=p,
        a_rate=(both + a_only) / len(shared) if shared else 0.0,
        b_rate=(both + b_only) / len(shared) if shared else 0.0,
    )


def tasks_needed(baseline: float, effect: float, power: float = 0.80) -> int:
    """Roughly how many tasks an unpaired comparison would need.

    Printed alongside results so nobody reports a difference their task set could
    never have detected. Pairing does better than this, but the number is a
    useful floor.
    """
    # Clamp away from the boundaries: the normal approximation is undefined at
    # exactly 0 or 1, and a rate of 1.0 is common on small task sets.
    p1 = min(max(baseline, 0.01), 0.99)
    p2 = min(max(baseline + effect, 0.01), 0.99)
    if abs(p2 - p1) < 1e-9:
        return 0
    z_alpha, z_beta = 1.96, 0.84 if power <= 0.8 else 1.28
    pooled = (p1 + p2) / 2
    numerator = (
        z_alpha * math.sqrt(2 * pooled * (1 - pooled))
        + z_beta * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))
    ) ** 2
    return math.ceil(numerator / (p2 - p1) ** 2)


# --- Effect sizes (#72) -------------------------------------------------------
#
# The difference in solve rate, after minus before, with a 95% interval, using
# every attempt: a task solved 2 of 3 times counts as 2/3, not as a majority
# vote. One test and one interval, chosen so they rarely disagree, and the
# verdict calls a difference clear only when both do.
#
# - The test is an exact paired sign-flip (permutation) test on per-task
#   differences. With one attempt per task on each side it is identical to the
#   exact McNemar test.
# - The interval is Newcombe's paired score interval when every task has one
#   attempt per side (well behaved at 0% and 100%, where small agent task sets
#   live), and otherwise a seeded bootstrap that resamples whole tasks, keeping
#   each task's repeats together.

from fractions import Fraction
from math import lcm
import random


def fractions_by_task(records: list[dict], key=lambda r: bool(r["solved"])) -> dict[str, tuple[int, int]]:
    """task -> (attempts where key holds, attempts)."""
    tally: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in records:
        t = tally[r["task_id"]]
        t[0] += 1 if key(r) else 0
        t[1] += 1
    return {task: (k, n) for task, (k, n) in tally.items()}


def sign_flip_p(diffs: list[Fraction], seed: int = 0, draws: int = 20000) -> float:
    """Two-sided p-value: how often random signs give a total at least as extreme.

    Exact, by counting sign patterns over integer-scaled differences; a seeded
    Monte Carlo estimate only if the scaled range is enormous.
    """
    nonzero = [d for d in diffs if d != 0]
    if not nonzero:
        return 1.0
    scale = 1
    for d in nonzero:
        scale = lcm(scale, d.denominator)
    values = [abs(int(d * scale)) for d in nonzero]
    observed = abs(sum(int(d * scale) for d in nonzero))
    if sum(values) <= 200_000:
        counts = {0: 1}
        for v in values:
            nxt: dict[int, int] = defaultdict(int)
            for total, ways in counts.items():
                nxt[total + v] += ways
                nxt[total - v] += ways
            counts = nxt
        extreme = sum(ways for total, ways in counts.items() if abs(total) >= observed)
        return min(1.0, extreme / 2 ** len(values))
    rng = random.Random(seed)
    hits = sum(1 for _ in range(draws)
               if abs(sum(v if rng.random() < 0.5 else -v for v in values)) >= observed)
    return (hits + 1) / (draws + 1)


def newcombe_paired(both: int, b_only: int, a_only: int, neither: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for rate(B) - rate(A) on paired binary outcomes (Newcombe 1998, method 10)."""
    n = both + b_only + a_only + neither
    if n == 0:
        return (-1.0, 1.0)
    p1, p2 = (both + b_only) / n, (both + a_only) / n
    l1, u1 = wilson(both + b_only, n, z)
    l2, u2 = wilson(both + a_only, n, z)
    denom = (both + b_only) * (a_only + neither) * (both + a_only) * (b_only + neither)
    phi = (both * neither - b_only * a_only) / math.sqrt(denom) if denom else 0.0
    delta = math.sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2))
    epsilon = math.sqrt(max(0.0, (u1 - p1) ** 2 - 2 * phi * (u1 - p1) * (p2 - l2) + (p2 - l2) ** 2))
    return (max(-1.0, p1 - p2 - delta), min(1.0, p1 - p2 + epsilon))


def task_bootstrap(diffs: list[float], seed: int = 0, resamples: int = 10000) -> tuple[float, float]:
    """95% percentile interval for the mean per-task difference, resampling tasks."""
    n = len(diffs)
    if n == 0:
        return (-1.0, 1.0)
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(resamples))
    return (means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1])


@dataclass
class Effect:
    """How much B differs from A, with an interval and a paired test."""

    tasks: int
    a_rate: float          # mean over tasks of each task's solve fraction
    b_rate: float
    low: float
    high: float
    p_value: float
    method: str            # "newcombe" or "bootstrap"
    differing: int         # tasks whose solve fraction differs between A and B
    repeats: bool          # some task had more than one attempt on a side

    @property
    def delta(self) -> float:
        return self.b_rate - self.a_rate

    @property
    def significant(self) -> bool:
        return self.p_value < 0.05

    @property
    def excludes_zero(self) -> bool:
        return self.low > 0 or self.high < 0

    @property
    def kind(self) -> str:
        """identical, better, worse, unclear, or borderline (test and interval disagree)."""
        if self.differing == 0:
            return "identical"
        if self.significant and self.excludes_zero:
            return "better" if self.delta > 0 else "worse"
        if self.significant or self.excludes_zero:
            return "borderline"
        return "unclear"

    def describe(self, label_a: str = "A", label_b: str = "B") -> str:
        """The difference in plain words, in percentage points."""
        pts = lambda x: f"{x * 100:+.0f}"
        if self.differing == 0:
            return "Difference: none; both solved the same share of every task."
        if self.excludes_zero:
            return (f"Difference: {label_b} {pts(self.delta)} points against {label_a} "
                    f"(95% interval {pts(self.low)} to {pts(self.high)}).")
        return (f"Difference: {label_b} {pts(self.delta)} points against {label_a}, but the 95% "
                f"interval, {pts(self.low)} to {pts(self.high)}, includes no change.")

    def as_dict(self) -> dict:
        return {"tasks": self.tasks, "a_rate": round(self.a_rate, 4), "b_rate": round(self.b_rate, 4),
                "delta": round(self.delta, 4), "ci95": [round(self.low, 4), round(self.high, 4)],
                "p_value": round(self.p_value, 5), "method": self.method,
                "differing_tasks": self.differing, "repeats": self.repeats, "kind": self.kind}


def paired_effect(a: list[dict], b: list[dict], key=lambda r: bool(r["solved"]), seed: int = 0) -> Effect:
    """The paired difference B - A over the tasks both runs attempted."""
    fa, fb = fractions_by_task(a, key), fractions_by_task(b, key)
    shared = sorted(set(fa) & set(fb))
    if not shared:
        return Effect(0, 0.0, 0.0, -1.0, 1.0, 1.0, "none", 0, False)
    ra = {t: Fraction(*fa[t]) for t in shared}
    rb = {t: Fraction(*fb[t]) for t in shared}
    diffs = [rb[t] - ra[t] for t in shared]
    repeats = any(fa[t][1] > 1 or fb[t][1] > 1 for t in shared)
    if repeats:
        low, high = task_bootstrap([float(d) for d in diffs], seed)
        method = "bootstrap"
    else:
        both = sum(1 for t in shared if ra[t] == 1 and rb[t] == 1)
        b_only = sum(1 for t in shared if rb[t] == 1 and ra[t] == 0)
        a_only = sum(1 for t in shared if ra[t] == 1 and rb[t] == 0)
        low, high = newcombe_paired(both, b_only, a_only, len(shared) - both - b_only - a_only)
        method = "newcombe"
    n = len(shared)
    return Effect(
        tasks=n, a_rate=float(sum(ra.values()) / n), b_rate=float(sum(rb.values()) / n),
        low=low, high=high, p_value=sign_flip_p(diffs, seed), method=method,
        differing=sum(1 for d in diffs if d != 0), repeats=repeats)
