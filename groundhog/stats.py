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
                f"Only {self.discordant} task{'s differ' if self.discordant != 1 else ' differs'} between the conditions. "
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
from statistics import NormalDist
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


def _betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a, b), by Lentz's continued fraction."""
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    if x > (a + 1) / (a + b + 2):
        return 1.0 - _betainc(b, a, 1 - x)
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                     + a * math.log(x) + b * math.log(1 - x)) / a
    tiny = 1e-300
    c, d = 1.0, 1.0 - (a + b) * x / (a + 1)
    d = 1.0 / (d if abs(d) > tiny else tiny)
    f = d
    for m in range(1, 300):
        for num in (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)),
                    -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))):
            d = 1.0 + num * d
            d = 1.0 / (d if abs(d) > tiny else tiny)
            c = 1.0 + num / c
            c = c if abs(c) > tiny else tiny
            f *= c * d
        if abs(c * d - 1.0) < 1e-14:
            break
    return front * f


def t_quantile(q: float, df: int) -> float:
    """The q-quantile of Student's t with df degrees of freedom (exact, by bisection)."""
    def cdf(t: float) -> float:
        tail = 0.5 * _betainc(df / 2, 0.5, df / (df + t * t))
        return 1 - tail if t > 0 else tail
    lo, hi = -1e4, 1e4
    for _ in range(200):
        mid = (lo + hi) / 2
        if cdf(mid) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def task_bootstrap(diffs: list[float], seed: int = 0, resamples: int = 10000) -> tuple[float, float]:
    """95% expanded percentile interval for the mean per-task difference, resampling tasks.

    The plain percentile bootstrap is too narrow on small task sets: in
    study/power/coverage.py it covered 94% on average at 20-36 tasks with
    repeats, and 90% in the worst cell. The expanded percentile (Hesterberg
    2015) reads the bootstrap at the tail Phi(-sqrt(n/(n-1)) * t(n-1)) instead
    of 2.5%, which brings average coverage to 95% at the cost of an interval
    about 5% wider at 36 tasks.
    """
    n = len(diffs)
    if n == 0:
        return (-1.0, 1.0)
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(resamples))
    tail = 0.025
    if n >= 2:
        tail = NormalDist().cdf(-math.sqrt(n / (n - 1)) * t_quantile(0.975, n - 1))
    return (means[int(tail * resamples)], means[min(resamples - 1, math.ceil((1 - tail) * resamples) - 1)])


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


# --- Paired power (#73) ---------------------------------------------------------
#
# How many tasks a paired comparison needs, and the smallest change a finished
# run could have detected. The verdict's test works on per-task differences
# d = (after's solve fraction) - (before's), so power depends on the effect E
# and the variance of d. With one attempt per task this is the McNemar sample
# size of Connor (1987), where Var(d) = (discordant share) - E^2; with repeats
# Var(d) splits into how much tasks really differ (between) plus attempt luck
# (within / repeats), which is why repeats help. Normal approximation; checked
# against simulation in study/power/.

from statistics import NormalDist

_N = NormalDist()


def diff_floor(effect: float, repeats: int = 1) -> float:
    """The smallest Var(d) any setup with this effect can have.

    One attempt per task makes d -1, 0 or 1, so Var(d) >= |E|(1-|E|). With R
    repeats the least noisy way to move the mean by E is to move every task by
    E, leaving only attempt luck: |E|(1-|E|)/R.
    """
    e = min(abs(effect), 1.0)
    return e * (1 - e) / max(1, repeats)


def tasks_for(effect: float, variance: float, alpha: float = 0.05, power: float = 0.80) -> int:
    """Tasks a paired test needs to detect `effect` with the given Var(d) under it."""
    e = abs(effect)
    if e == 0:
        return 0
    v = max(variance, 0.0)
    za, zb = _N.inv_cdf(1 - alpha / 2), _N.inv_cdf(power)
    return max(2, math.ceil((za * math.sqrt(v + e * e) + zb * math.sqrt(v)) ** 2 / (e * e)))


def power_of(tasks: int, effect: float, variance: float, alpha: float = 0.05) -> float:
    """Approximate power of the paired test with this many tasks."""
    e, v = abs(effect), max(variance, 0.0)
    if e == 0 or tasks <= 0:
        return alpha
    if v == 0:
        return 1.0
    za = _N.inv_cdf(1 - alpha / 2)
    return _N.cdf((e * math.sqrt(tasks) - za * math.sqrt(v + e * e)) / math.sqrt(v))


def detectable(tasks: int, variance: float = 0.0, repeats: int = 1,
               alpha: float = 0.05, power: float = 0.80) -> float:
    """The smallest change (0-1) this many tasks detect with the given power.

    `variance` is Var(d) as measured; it is never taken below diff_floor, so a
    run that happened to show no noise still gets an honest answer.
    """
    if tasks < 2:
        return 1.0
    lo, hi = 0.0, 1.0
    for _ in range(50):
        mid = (lo + hi) / 2
        if tasks_for(mid, max(variance, diff_floor(mid, repeats)), alpha, power) <= tasks:
            hi = mid
        else:
            lo = mid
    return hi


@dataclass
class Noise:
    """What a run says about Var(d): how much tasks differ, and attempt luck."""

    tasks: int
    repeats: int            # typical attempts per task per side
    variance: float         # Var(d) observed at these repeats
    within: float | None    # attempt-luck variance of one attempt, both sides summed; None without repeats
    between: float | None   # Var(d) left once attempt luck is removed
    before_rate: float

    def at(self, repeats: int) -> float:
        """Var(d) expected with a different number of repeats."""
        if self.within is None or self.between is None:
            return self.variance
        return self.between + self.within / max(1, repeats)


def noise(a: list[dict], b: list[dict]) -> Noise:
    """Estimate Noise from two runs over the same tasks."""
    fa, fb = fractions_by_task(a), fractions_by_task(b)
    shared = sorted(set(fa) & set(fb))
    counts = sorted(n for t in shared for n in (fa[t][1], fb[t][1]))
    repeats = counts[len(counts) // 2] if counts else 1
    if len(shared) < 2:
        return Noise(len(shared), repeats, 0.0, None, None, 0.0)
    diffs = [fb[t][0] / fb[t][1] - fa[t][0] / fa[t][1] for t in shared]
    mean = sum(diffs) / len(diffs)
    variance = sum((d - mean) ** 2 for d in diffs) / (len(diffs) - 1)
    before_rate = sum(fa[t][0] / fa[t][1] for t in shared) / len(shared)
    if min(counts) < 2:
        return Noise(len(shared), repeats, variance, None, None, before_rate)

    def luck(k: int, n: int) -> float:  # unbiased variance of one attempt
        p = k / n
        return p * (1 - p) * n / (n - 1)

    within = sum(luck(*fa[t]) + luck(*fb[t]) for t in shared) / len(shared)
    of_means = sum(luck(*fa[t]) / fa[t][1] + luck(*fb[t]) / fb[t][1] for t in shared) / len(shared)
    return Noise(len(shared), repeats, variance, within, max(0.0, variance - of_means), before_rate)


# --- Secondary outcomes (#78) -------------------------------------------------


def holm(p_values: list[float]) -> list[float]:
    """Holm-adjusted p-values, in the input order (step-down, monotone, capped at 1)."""
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [1.0] * len(p_values)
    running = 0.0
    m = len(p_values)
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


@dataclass
class PairedValue:
    """B - A on a per-attempt measure, averaged within each task, paired over tasks."""

    tasks: int
    a_mean: float
    b_mean: float
    low: float
    high: float
    p_value: float

    @property
    def delta(self) -> float:
        return self.b_mean - self.a_mean

    @property
    def excludes_zero(self) -> bool:
        return self.low > 0 or self.high < 0


def paired_values(a: list[dict], b: list[dict], value, binary: bool = False, seed: int = 0) -> PairedValue | None:
    """Paired comparison of value(record) (None = unknown, skipped) over tasks both sides measured."""
    def per_task(records):
        tally: dict[str, list[float]] = defaultdict(list)
        for r in records:
            v = value(r)
            if v is not None:
                tally[r["task_id"]].append(float(v))
        return tally
    ta, tb = per_task(a), per_task(b)
    shared = sorted(set(ta) & set(tb))
    if not shared:
        return None
    if binary:
        fa = [r for r in a if r["task_id"] in shared and value(r) is not None]
        fb = [r for r in b if r["task_id"] in shared and value(r) is not None]
        e = paired_effect(fa, fb, key=lambda r: bool(value(r)), seed=seed)
        return PairedValue(e.tasks, e.a_rate, e.b_rate, e.low, e.high, e.p_value)
    ma = {t: sum(ta[t]) / len(ta[t]) for t in shared}
    mb = {t: sum(tb[t]) / len(tb[t]) for t in shared}
    diffs = [mb[t] - ma[t] for t in shared]
    low, high = task_bootstrap(diffs, seed)
    p = sign_flip_p([Fraction(d).limit_denominator(1000) for d in diffs], seed)
    n = len(shared)
    return PairedValue(n, sum(ma.values()) / n, sum(mb.values()) / n, low, high, p)
