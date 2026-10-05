#!/usr/bin/env python3
"""Power analysis for `groundhog ab` (#73).

How big a difference can `ab` detect, given how many tasks and repeats it runs?
Monte Carlo over a simple model of agent behaviour, stdlib only and seeded:

  * Each task i has a latent ease z_i ~ Normal(0, 1).
  * The before-setup solves task i with probability p_i = sigmoid(mu + sigma * z_i).
  * The after-setup solves it with probability sigmoid(mu + delta + sigma * z_i).
  * Every attempt is an independent Bernoulli draw from its task's probability.

mu and delta are chosen so the before rate is B and the after rate is B + E
(averaged over tasks). sigma sets how much of the outcome is fixed by the task
rather than by the luck of the attempt: a large sigma means tasks are nearly
always solved or nearly always failed, so repeats add little; a small sigma
means attempts flip often.

Two tests are scored on each simulated A/B:

  mcnemar  what `ab` does today: collapse repeats by majority vote, then an
           exact two-sided McNemar test (groundhog.stats.mcnemar).
  cluster  a paired test on per-task solve fractions: mean of (after - before)
           over tasks, divided by its standard error, against a t critical
           value (the clustered SE of Miller 2024, arXiv 2411.00640).

Run:  python study/power/power.py            (writes results.json next to it)
"""

from __future__ import annotations

import json
import math
import random
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from groundhog.stats import binomial_tail  # noqa: E402

HERE = Path(__file__).resolve().parent
ALPHA = 0.05
SIMS = 4000
SEED = 20261004

BASELINES = (0.50, 0.80, 0.95)
EFFECTS = (-0.20, -0.15, -0.10, -0.07, -0.05, -0.03, -0.02, 0.0, 0.02, 0.03, 0.05, 0.07, 0.10, 0.15, 0.20)
TASKS = (20, 36, 50, 100, 200, 400)
REPEATS = (1, 3, 5)
SIGMAS = (1.5, 3.0)

# Quadrature for averaging over task ease: 400 equal-probability normal quantiles.
GRID = [None] * 400


def _norm_ppf(q: float) -> float:
    # Acklam's rational approximation; accurate to ~1e-9, plenty here.
    a = (-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00)
    b = (-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549671010322303e00, 4.374664141464968e00, 2.938163982698783e00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00, 3.754408661907416e00)
    lo = 0.02425
    if q < lo:
        r = math.sqrt(-2 * math.log(q))
        return (((((c[0] * r + c[1]) * r + c[2]) * r + c[3]) * r + c[4]) * r + c[5]) / \
               ((((d[0] * r + d[1]) * r + d[2]) * r + d[3]) * r + 1)
    if q > 1 - lo:
        return -_norm_ppf(1 - q)
    r = q - 0.5
    s = r * r
    return (((((a[0] * s + a[1]) * s + a[2]) * s + a[3]) * s + a[4]) * s + a[5]) * r / \
           (((((b[0] * s + b[1]) * s + b[2]) * s + b[3]) * s + b[4]) * s + 1)


GRID = [_norm_ppf((k + 0.5) / 400) for k in range(400)]


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x)) if x > -700 else 0.0


def mean_rate(shift: float, sigma: float) -> float:
    return sum(sigmoid(shift + sigma * z) for z in GRID) / len(GRID)


def solve_shift(target: float, sigma: float) -> float:
    """The logit location whose average solve rate over tasks is `target`."""
    lo, hi = -40.0, 40.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if mean_rate(mid, sigma) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def retest_disagreement(rate: float, sigma: float) -> float:
    """Expected share of tasks on which two single runs of the SAME setup disagree."""
    mu = solve_shift(rate, sigma)
    return sum(2 * p * (1 - p) for p in (sigmoid(mu + sigma * z) for z in GRID)) / len(GRID)


# t critical values (two-sided, alpha 0.05) for df = n - 1 at the task counts used.
def t_crit(df: int) -> float:
    # Cornish-Fisher expansion of the t quantile around z = 1.959964; exact to 3
    # decimals for df >= 10, which covers every task count simulated here.
    z = 1.959963984540054
    g1 = (z ** 3 + z) / 4
    g2 = (5 * z ** 5 + 16 * z ** 3 + 3 * z) / 96
    g3 = (3 * z ** 7 + 19 * z ** 5 + 17 * z ** 3 - 15 * z) / 384
    return z + g1 / df + g2 / df ** 2 + g3 / df ** 3


def mcnemar_p(a_only: int, b_only: int) -> float:
    n = a_only + b_only
    if n == 0:
        return 1.0
    return min(1.0, 2 * binomial_tail(min(a_only, b_only), n))


def cell(args: tuple) -> dict:
    baseline, effect, n_tasks, repeats, sigma, seed = args
    rng = random.Random(seed)
    mu = solve_shift(baseline, sigma)
    delta = solve_shift(baseline + effect, sigma) - mu
    crit = t_crit(n_tasks - 1)
    hits = {"mcnemar": [0, 0], "cluster": [0, 0]}  # [rejections, rejections in the true direction]
    for _ in range(SIMS):
        a_only = b_only = 0
        diffs = []
        for _task in range(n_tasks):
            z = rng.gauss(0, 1)
            pa = sigmoid(mu + sigma * z)
            pb = sigmoid(mu + delta + sigma * z)
            sa = sum(rng.random() < pa for _ in range(repeats))
            sb = sum(rng.random() < pb for _ in range(repeats))
            ma, mb = sa * 2 > repeats, sb * 2 > repeats
            a_only += ma and not mb
            b_only += mb and not ma
            diffs.append((sb - sa) / repeats)
        # Today's verdict.
        if mcnemar_p(a_only, b_only) < ALPHA:
            hits["mcnemar"][0] += 1
            hits["mcnemar"][1] += (b_only > a_only) == (effect > 0)
        # Paired test on per-task fractions.
        m = sum(diffs) / n_tasks
        var = sum((d - m) ** 2 for d in diffs) / (n_tasks - 1)
        if var > 0 and abs(m) / math.sqrt(var / n_tasks) > crit:
            hits["cluster"][0] += 1
            hits["cluster"][1] += (m > 0) == (effect > 0)
    return {
        "baseline": baseline, "effect": effect, "tasks": n_tasks, "repeats": repeats, "sigma": sigma,
        **{f"{k}_reject": v[0] / SIMS for k, v in hits.items()},
        **{f"{k}_power": v[1] / SIMS for k, v in hits.items()},
    }


def main() -> None:
    jobs = []
    for sigma in SIGMAS:
        for baseline in BASELINES:
            for effect in EFFECTS:
                if not 0.005 <= baseline + effect <= 0.995:
                    continue
                for n in TASKS:
                    for r in REPEATS:
                        seed = hash((SEED, baseline, effect, n, r, sigma)) & 0xFFFFFFFF
                        jobs.append((baseline, effect, n, r, sigma, seed))
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(cell, jobs, chunksize=4))
    calibration = {
        f"sigma={s}": {f"rate={b}": round(retest_disagreement(b, s), 4) for b in (0.5, 0.8, 0.92, 0.95, 0.97)}
        for s in SIGMAS
    }
    out = {"sims_per_cell": SIMS, "seed": SEED, "alpha": ALPHA,
           "retest_disagreement": calibration, "cells": rows}
    (HERE / "results.json").write_text(json.dumps(out, indent=1))
    print(f"{len(rows)} cells written to {HERE / 'results.json'}")


if __name__ == "__main__":
    main()
