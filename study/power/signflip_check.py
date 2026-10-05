#!/usr/bin/env python3
"""Check the paired sign-flip permutation test on per-task fractions.

Under "the two setups are the same", which arm a task's attempts came from is
exchangeable, so flipping the sign of each task's difference is exact. This
runs it on the cells where the clustered t-test ran slightly hot.
"""
import json, math, random, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import power as P

SIMS, FLIPS = 2000, 999

def signflip_p(diffs, rng):
    nz = [d for d in diffs if d]
    if not nz:
        return 1.0
    obs = abs(sum(nz))
    hits = sum(abs(sum(d if rng.random() < .5 else -d for d in nz)) >= obs - 1e-12 for _ in range(FLIPS))
    return (hits + 1) / (FLIPS + 1)

def cell(args):
    b, e, n, r, s, seed = args
    rng = random.Random(seed)
    mu = P.solve_shift(b, s); delta = P.solve_shift(b + e, s) - mu
    rej = pw = 0
    for _ in range(SIMS):
        diffs = []
        for _t in range(n):
            z = rng.gauss(0, 1)
            pa, pb = P.sigmoid(mu + s * z), P.sigmoid(mu + delta + s * z)
            diffs.append((sum(rng.random() < pb for _ in range(r)) - sum(rng.random() < pa for _ in range(r))) / r)
        if signflip_p(diffs, rng) < .05:
            rej += 1; pw += (sum(diffs) > 0) == (e > 0)
    return {"baseline": b, "effect": e, "tasks": n, "repeats": r, "sigma": s, "signflip_reject": rej / SIMS, "signflip_power": pw / SIMS}

if __name__ == "__main__":
    jobs = [(b, e, n, r, s, hash((b, e, n, r, s, 7)) & 0xFFFFFFFF)
            for (b, n, r, s) in [(0.5, 36, 5, 1.5), (0.5, 50, 1, 1.5), (0.8, 50, 5, 1.5), (0.8, 36, 1, 3.0),
                                 (0.8, 36, 5, 3.0), (0.95, 36, 5, 3.0), (0.95, 100, 3, 1.5), (0.8, 200, 5, 1.5)]
            for e in ((0.0, -0.05, -0.10) if b > .5 else (0.0, -0.10))]
    with ProcessPoolExecutor() as pool:
        rows = list(pool.map(cell, jobs))
    (Path(__file__).parent / "signflip.json").write_text(json.dumps(rows, indent=1))
    for row in rows: print(row)
