#!/usr/bin/env python3
"""Coverage of candidate 95% intervals for the paired solve-rate difference.

The shipped #72 intervals covered 91-93% in validate_shipped.py on small task
sets. This compares, on the same model as power.py, how often each candidate
interval contains the true difference:

  newcombe   Newcombe's paired score interval (one attempt per task only)
  pct        percentile bootstrap over tasks (what #72 shipped for repeats)
  bca        bias-corrected and accelerated bootstrap (Efron 1987)
  pct_exp    expanded percentile bootstrap (Hesterberg 2015): percentile at
             tail Phi(-sqrt(n/(n-1)) * t(n-1)) instead of 2.5%, which undoes the
             percentile interval's known narrowness for small n
  t          mean +/- t(n-1) * sd / sqrt(n)
  boot_t     studentized bootstrap

Run from the repo root: python study/power/coverage.py (writes coverage.json).
"""
import json, math, random, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import NormalDist

sys.path.insert(0, "."); sys.path.insert(0, "study/power")
import power as P
from groundhog.stats import newcombe_paired

HERE = Path(__file__).resolve().parent
SIMS, B = 1000, 2000
N = NormalDist()


def t_quant(df):  # two-sided 95%
    return P.t_crit(df)


def intervals(diffs, rng, single):
    n = len(diffs)
    m = sum(diffs) / n
    sd = math.sqrt(sum((d - m) ** 2 for d in diffs) / (n - 1))
    se = sd / math.sqrt(n)
    out = {"t": (m - t_quant(n - 1) * se, m + t_quant(n - 1) * se)}
    means, stats_t = [], []
    for _ in range(B):
        s = rng.choices(diffs, k=n)
        mm = sum(s) / n
        means.append(mm)
        v = sum((x - mm) ** 2 for x in s) / (n - 1)
        sse = math.sqrt(v / n)
        stats_t.append((mm - m) / sse if sse > 0 else 0.0)
    means.sort(); stats_t.sort()
    lo_i, hi_i = int(0.025 * B), int(0.975 * B) - 1
    out["pct"] = (means[lo_i], means[hi_i])
    tail = N.cdf(-math.sqrt(n / (n - 1)) * t_quant(n - 1))
    out["pct_exp"] = (means[int(tail * B)], means[min(B - 1, int((1 - tail) * B))])
    if se > 0:
        out["boot_t"] = (m - stats_t[hi_i] * se, m - stats_t[lo_i] * se)
    else:
        out["boot_t"] = (m, m)
    # BCa
    below = sum(1 for x in means if x < m) + 0.5 * sum(1 for x in means if x == m)
    p0 = min(max(below / B, 1 / B), 1 - 1 / B)
    z0 = N.inv_cdf(p0)
    total = sum(diffs)
    jack = [(total - d) / (n - 1) for d in diffs]
    jm = sum(jack) / n
    num = sum((jm - j) ** 3 for j in jack)
    den = 6 * sum((jm - j) ** 2 for j in jack) ** 1.5
    acc = num / den if den else 0.0
    bounds = []
    for q in (0.025, 0.975):
        zq = N.inv_cdf(q)
        adj = N.cdf(z0 + (z0 + zq) / (1 - acc * (z0 + zq)))
        k = min(B - 1, max(0, int(adj * B)))
        bounds.append(means[k])
    out["bca"] = tuple(bounds)
    return out


def cell(args):
    b, e, n, r, s, seed = args
    rng = random.Random(seed)
    mu = P.solve_shift(b, s); delta = P.solve_shift(b + e, s) - mu
    true = P.mean_rate(mu + delta, s) - P.mean_rate(mu, s)
    hits, widths = {}, {}
    for _ in range(SIMS):
        diffs, cells = [], [0, 0, 0, 0]  # both, b_only, a_only, neither
        for _t in range(n):
            z = rng.gauss(0, 1)
            pa, pb = P.sigmoid(mu + s * z), P.sigmoid(mu + delta + s * z)
            ka = sum(rng.random() < pa for _ in range(r)); kb = sum(rng.random() < pb for _ in range(r))
            diffs.append((kb - ka) / r)
            if r == 1:
                cells[{(1, 1): 0, (0, 1): 1, (1, 0): 2, (0, 0): 3}[(ka, kb)]] += 1
        ivs = intervals(diffs, rng, r == 1)
        if r == 1:
            ivs["newcombe"] = newcombe_paired(*cells)
        for name, (lo, hi) in ivs.items():
            hits[name] = hits.get(name, 0) + (lo - 1e-12 <= true <= hi + 1e-12)
            widths[name] = widths.get(name, 0) + (hi - lo)
    return {"baseline": b, "effect": e, "tasks": n, "repeats": r, "sigma": s,
            "coverage": {k: round(v / SIMS, 4) for k, v in hits.items()},
            "width": {k: round(v / SIMS, 4) for k, v in widths.items()}}


if __name__ == "__main__":
    jobs = [(b, e, n, r, s, hash((b, e, n, r, s, 11)) & 0xFFFFFFFF)
            for s in (1.5, 3.0) for b in (0.8, 0.95) for e in (0.0, -0.10)
            for n in (20, 36, 100) for r in (1, 3, 5)]
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(cell, jobs))
    (HERE / "coverage.json").write_text(json.dumps({"sims": SIMS, "resamples": B, "cells": rows}, indent=1))
    names = sorted({k for r in rows for k in r["coverage"]})
    for name in names:
        cov = [r["coverage"][name] for r in rows if name in r["coverage"]]
        small = [r["coverage"][name] for r in rows if name in r["coverage"] and r["tasks"] <= 36]
        print(f"{name:<9} cells {len(cov):>3}  mean {sum(cov)/len(cov):.3f}  min {min(cov):.3f}  "
              f"small-n mean {sum(small)/len(small):.3f} min {min(small):.3f}")
