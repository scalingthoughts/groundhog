#!/usr/bin/env python3
"""Does stats.power_of (the normal-approximation formula #73 ships) agree with
the simulation? For every cell with an effect, compute Var(d) under the model
exactly and compare predicted power with the simulated per-task test and the
exact sign-flip test. Run from the repo root after power.py."""
import json, sys
from pathlib import Path
sys.path.insert(0, "."); sys.path.insert(0, "study/power")
import power as P
from groundhog.stats import power_of

HERE = Path(__file__).resolve().parent


def model_variance(b, e, r, s):
    mu = P.solve_shift(b, s); delta = P.solve_shift(b + e, s) - mu
    pa = [P.sigmoid(mu + s * z) for z in P.GRID]; pb = [P.sigmoid(mu + delta + s * z) for z in P.GRID]
    d = [y - x for x, y in zip(pa, pb)]; m = sum(d) / len(d)
    between = sum((x - m) ** 2 for x in d) / len(d)
    luck = sum(x * (1 - x) + y * (1 - y) for x, y in zip(pa, pb)) / len(d)
    return between + luck / r


cells = json.loads((HERE / "results.json").read_text())["cells"]
flip = {(c["baseline"], c["effect"], c["tasks"], c["repeats"], c["sigma"]): c["signflip_power"]
        for c in json.loads((HERE / "signflip.json").read_text())}
rows = []
for c in cells:
    if c["effect"] == 0:
        continue
    v = model_variance(c["baseline"], c["effect"], c["repeats"], c["sigma"])
    key = (c["baseline"], c["effect"], c["tasks"], c["repeats"], c["sigma"])
    rows.append({**{k: c[k] for k in ("baseline", "effect", "tasks", "repeats", "sigma")},
                 "predicted": round(power_of(c["tasks"], c["effect"], v), 4),
                 "per_task": c["cluster_power"], "sign_flip": flip.get(key)})
err = [r["predicted"] - r["per_task"] for r in rows]
ferr = [r["predicted"] - r["sign_flip"] for r in rows if r["sign_flip"] is not None]
summary = {"cells": len(rows),
           "vs_per_task": {"mean": round(sum(err) / len(err), 4), "mean_abs": round(sum(map(abs, err)) / len(err), 4),
                           "max_over": round(max(err), 4), "max_under": round(min(err), 4)},
           "vs_sign_flip": {"cells": len(ferr), "mean": round(sum(ferr) / len(ferr), 4),
                            "mean_abs": round(sum(map(abs, ferr)) / len(ferr), 4)}}
(HERE / "formula-check.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=1))
print(json.dumps(summary, indent=1))
