#!/usr/bin/env python3
"""Check the shipped #72 verdict (stats.paired_effect) against the power model.

Reports, per cell: how often the verdict says clearly better/worse, how often in
the right direction, how often borderline, and how often the 95% interval covers
the true difference. Run from the repo root.
"""
import sys, random, json
from concurrent.futures import ProcessPoolExecutor
sys.path.insert(0, '.'); sys.path.insert(0, 'study/power')
import power as P
from groundhog.stats import paired_effect
SIMS = 600
def cell(args):
    b, e, n, r, s, seed = args
    rng = random.Random(seed)
    mu = P.solve_shift(b, s); delta = P.solve_shift(b + e, s) - mu
    true = P.mean_rate(mu + delta, s) - P.mean_rate(mu, s)
    clear = right = cover = border = 0
    for i in range(SIMS):
        A, B = [], []
        for t in range(n):
            z = rng.gauss(0, 1)
            pa, pb = P.sigmoid(mu + s*z), P.sigmoid(mu + delta + s*z)
            for k in range(r):
                A.append({"task_id": str(t), "solved": rng.random() < pa})
                B.append({"task_id": str(t), "solved": rng.random() < pb})
        ef = paired_effect(A, B, seed=i)
        k = ef.kind
        clear += k in ("better", "worse"); border += k == "borderline"
        right += (k == "better") if e > 0 else (k == "worse") if e < 0 else 0
        cover += ef.low <= true <= ef.high
    return dict(baseline=b, effect=e, tasks=n, repeats=r, sigma=s, clear=clear/SIMS,
                power=right/SIMS, borderline=border/SIMS, ci_coverage=cover/SIMS)
jobs = [(b, e, n, r, s, hash((b, e, n, r, s)) & 0xffffffff)
        for (b, n, r, s) in [(0.8, 20, 3, 1.5), (0.8, 36, 1, 3.0), (0.8, 36, 5, 3.0), (0.95, 36, 5, 3.0), (0.5, 20, 5, 1.5), (0.95, 100, 3, 1.5)]
        for e in (0.0, -0.10)]
if __name__ == '__main__':
  with ProcessPoolExecutor() as ex:
    for row in ex.map(cell, jobs): print(json.dumps(row))
