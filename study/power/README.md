# How big a change can `groundhog ab` detect?

A power analysis for `ab` (#73), done before building more on top of it.

**Short answer: in the setup most users will run (one repo, a few dozen tasks, one attempt each), `ab` misses anything smaller than about a 20-point drop. Today's test also throws away most of the information that repeats add. A paired test on per-task solve fractions fixes the second problem and makes `--repeats 5` worth running. Neither change helps with improvements to an agent that already solves about 95%: no task set we have leaves room to measure them.**

## Method

Monte Carlo, stdlib only, seeded (`power.py`, 4,000 simulated A/B runs per cell; `signflip_check.py`, 2,000 per cell).

- Each task has a latent ease `z ~ N(0,1)`. The before-setup solves it with probability `sigmoid(mu + sigma*z)`, the after-setup with `sigmoid(mu + delta + sigma*z)`. Attempts are independent draws.
- `mu` and `delta` are set so the before rate is B and the after rate is B + E, averaged over tasks.
- `sigma` controls how much of an outcome is fixed by the task rather than by the luck of the attempt. Two values bracket what we've seen. Two independent Sonnet 5 runs over the same 36 tasks (`study/casestudy/sonnet-5.jsonl` and the unsandboxed `results/frontier-sonnet-5-*.jsonl`) disagreed on 1 task (2.8%, 95% CI about 0.5-14%). The model predicts 3.8% (sigma = 3) and 5.2% (sigma = 1.5) at a 97% rate. We had no run with repeats when this was written, so sigma was the weakest assumption; Addendum 3 checks it against one.
- Grid: before rate 50/80/95%; effect ±2, 3, 5, 7, 10, 15, 20 points; 20 to 400 tasks; 1, 3 or 5 repeats.
- "Detected" means significant at α = 0.05 **and** in the right direction. The minimum detectable effect (MDE) below is the smallest effect on the grid with ≥80% power, so it is rounded up to the next grid value.

Three tests were run on the same simulated data:

| name | what it does |
|---|---|
| **today** | What `ab`/`compare` do now (`stats.mcnemar`): collapse each task's repeats to a majority vote, then exact McNemar. |
| **per-task** | Per-task solve fraction after minus before, then a paired t-test on the mean (the clustered standard error of Miller 2024). |
| **sign-flip** | The same per-task differences, with an exact sign-flip permutation test (999 flips). With 1 repeat this reduces to McNemar. |

## Results

### 1. With few tasks and no repeats, only very large regressions show up

At 36 tasks × 1 attempt, the case-study design, with a before rate of 80% (sigma = 3):

| true drop | today | per-task |
|---|---|---|
| 5 points | 4% | 9% |
| 10 points | 14% | 25% |
| 15 points | 34% | 48% |
| 20 points | 59% | 71% |

At a 95% before rate, a 10-point drop is caught 15% of the time. The Sonnet 5 vs Haiku 4.5 case study (36/36 vs 33/36, p = 0.25) is exactly what this design produces for a real 8-point difference: a null that means "we don't know".

### 2. Majority vote throws repeats away; per-task fractions use them

Same simulated runs, power to detect the drop:

| before | tasks × repeats | sigma | drop | today | per-task | sign-flip |
|---|---|---|---|---|---|---|
| 80% | 36 × 5 | 3 | 10 | 17% | 83% | 77% |
| 95% | 36 × 5 | 3 | 10 | 10% | 95% | 90% |
| 95% | 36 × 5 | 3 | 5 | 0.4% | 51% | 40% |
| 80% | 50 × 5 | 1.5 | 5 | 7% | 31% | 27% |
| 95% | 100 × 3 | 1.5 | 5 | 17% | 71% | 65% |
| 80% | 200 × 5 | 1.5 | 5 | 45% | 87% | 85% |

With majority vote, five attempts per task buy almost nothing: a task that goes from 5/5 to 3/5 still counts as "solved" on both sides. Near the ceiling, the majority-vote test almost never rejects even when the null is true (0-4.5% false positives), so it is safe only in the useless sense.

### 3. False positives

Rejection rate when the two setups are identical, across all cells:

| test | min | max |
|---|---|---|
| today | 0.0% | 4.5% |
| per-task (t) | 0.2% | 6.3% |
| sign-flip | 0.95% | 4.25% (22 cells checked) |

The t-test runs slightly hot (5.3-6.3%) in about a dozen cells, which is more than Monte Carlo error alone (about ±0.7% at 4,000 sims). The sign-flip test is exact by construction, because under "no difference" which arm an attempt came from is exchangeable. It gives up a few points of power for that.

### 4. Improvements near the ceiling can't be measured

At a 95% before rate, the most an agent can gain is 5 points, and the grid's largest feasible gain is 3. Detecting a 3-point gain at 80% power needs roughly 100 tasks × 5 repeats (sigma = 3) or 200 × 3 (sigma = 1.5). Sonnet 5 solved 36/36 case-study tasks and 26/27 hard tasks, so for a frontier agent on these packs, **`ab` can show that a change didn't hurt; it can't show that it helped.**

### 5. What it costs

Each cell is 2 × tasks × repeats agent attempts. From the case study: median 69-77 s per attempt (168 s on hard tasks), $0.12-0.19 API-equivalent.

| goal (sigma = 3, per-task test) | design | attempts | serial agent time | approx. cost |
|---|---|---|---|---|
| catch a 10-pt drop from 95% | 36 × 5 | 360 | ~7-8 h | ~$55 |
| catch a 10-pt drop from 80% | 36 × 5 | 360 | ~7-8 h | ~$55 |
| catch a 5-pt drop from 95% | 100 × 3 | 600 | ~12 h | ~$90 |
| catch a 5-pt drop from 80% | 200 × 3 | 1,200 | ~25 h | ~$180 |

A single repo rarely has hundreds of tasks: the seven seed repos validated between 4 and 44 medium/hard tasks each (`study/hard/validated-*.jsonl`). On your own code, **repeats are the lever you actually have, not task count**, which makes finding 2 above the important one.

## What this means for `ab`

1. **Replace majority vote with a paired test on per-task solve fractions** (#72). Use the sign-flip test for the verdict, since it's exact, stdlib-only and cheap at these sizes. Report the mean difference with a bootstrap or clustered CI alongside it. With 1 repeat, this gives the same answer as today's McNemar.
2. **Print the MDE with every verdict** (#73): "with 36 tasks × 1 attempt you could only have detected a drop of about 20 points". A null should never read as "no difference" without it.
3. **Default to `--repeats 3`, and recommend 5** when the task set is under about 50. Repeats are cheap to explain and cost the same as extra tasks.
4. **`--plan` is worth building**: a 5-task × 2-repeat pilot gives the before rate and the within-task flip rate (our sigma), and from those the table above becomes a recommendation.
5. **Say plainly that `ab` is a regression check for strong agents.** Measuring gains needs tasks the agent fails, which no current pack provides for Sonnet 5 (#62).

## Limits

- No dataset has repeated attempts by the same agent on the same task, so sigma is bracketed, not measured. A 36 × 5 Sonnet run would pin it down (and is itself a useful `ab` sanity check: Sonnet vs Sonnet should come out null).
- Real effects aren't a uniform logit shift. A change that fixes a few specific tasks and breaks none concentrates discordance, and McNemar-style tests do better on that than this model suggests.
- Tasks are treated as independent. Tasks from the same repo are correlated, which makes real intervals wider than these.
- Only the solve rate is analysed. Breakage and test-edit rates are rarer events and need more data still.

## Appendix: minimum detectable effect, all cells

"today" = majority vote + McNemar; "per-task" = paired t on per-task fractions. Values are in points, rounded up to the grid (2, 3, 5, 7, 10, 15, 20).

**Drops, sigma = 3.0** (smallest drop in points detected 80% of the time; — = none up to 20 points)

| before rate | repeats | test | 20 tasks | 36 tasks | 50 tasks | 100 tasks | 200 tasks | 400 tasks |
|---|---|---|---|---|---|---|---|---|
| 50% | 1 | today | — | — | — | 15 | 15 | 7 |
| 50% | 1 | per-task | — | — | 20 | 15 | 10 | 7 |
| 50% | 3 | today | — | — | 20 | 15 | 10 | 7 |
| 50% | 3 | per-task | 20 | 15 | 15 | 10 | 7 | 5 |
| 50% | 5 | today | — | — | 20 | 15 | 7 | 5 |
| 50% | 5 | per-task | 15 | 15 | 10 | 7 | 5 | 5 |
| 80% | 1 | today | — | — | — | 15 | 10 | 7 |
| 80% | 1 | per-task | — | — | 20 | 15 | 10 | 7 |
| 80% | 3 | today | — | — | 20 | 15 | 10 | 5 |
| 80% | 3 | per-task | 20 | 15 | 15 | 10 | 5 | 5 |
| 80% | 5 | today | — | 20 | 20 | 10 | 7 | 5 |
| 80% | 5 | per-task | 15 | 10 | 10 | 7 | 5 | 3 |
| 95% | 1 | today | — | — | 20 | 15 | 7 | 5 |
| 95% | 1 | per-task | — | 20 | 15 | 10 | 7 | 5 |
| 95% | 3 | today | — | — | 20 | 10 | 7 | 5 |
| 95% | 3 | per-task | 20 | 10 | 10 | 5 | 5 | 3 |
| 95% | 5 | today | — | — | 20 | 10 | 7 | 5 |
| 95% | 5 | per-task | 15 | 10 | 7 | 5 | 3 | 2 |

**Gains, sigma = 3.0** (smallest gain in points detected 80% of the time; — = none up to 20 points, or none possible below 100%)

| before rate | repeats | test | 20 tasks | 36 tasks | 50 tasks | 100 tasks | 200 tasks | 400 tasks |
|---|---|---|---|---|---|---|---|---|
| 50% | 1 | today | — | — | — | 15 | 10 | 10 |
| 50% | 1 | per-task | — | — | 20 | 15 | 10 | 7 |
| 50% | 3 | today | — | — | 20 | 15 | 10 | 7 |
| 50% | 3 | per-task | 20 | 15 | 15 | 10 | 7 | 5 |
| 50% | 5 | today | — | 20 | 20 | 15 | 7 | 5 |
| 50% | 5 | per-task | 15 | 15 | 10 | 7 | 5 | 5 |
| 80% | 1 | today | — | — | — | 15 | 10 | 7 |
| 80% | 1 | per-task | — | — | 15 | 15 | 10 | 7 |
| 80% | 3 | today | — | — | — | 10 | 7 | 5 |
| 80% | 3 | per-task | — | 15 | 10 | 7 | 5 | 5 |
| 80% | 5 | today | — | — | — | 10 | 7 | 5 |
| 80% | 5 | per-task | 15 | 10 | 10 | 5 | 5 | 3 |
| 95% | 1 | today | — | — | — | — | — | — |
| 95% | 1 | per-task | — | — | — | — | — | 3 |
| 95% | 3 | today | — | — | — | — | — | — |
| 95% | 3 | per-task | — | — | — | — | 3 | 2 |
| 95% | 5 | today | — | — | — | — | — | 3 |
| 95% | 5 | per-task | — | — | — | 3 | 3 | 2 |

**Drops, sigma = 1.5** (smallest drop in points detected 80% of the time; — = none up to 20 points)

| before rate | repeats | test | 20 tasks | 36 tasks | 50 tasks | 100 tasks | 200 tasks | 400 tasks |
|---|---|---|---|---|---|---|---|---|
| 50% | 1 | today | — | — | — | 20 | 15 | 10 |
| 50% | 1 | per-task | — | — | — | 20 | 15 | 10 |
| 50% | 3 | today | — | — | 20 | 15 | 10 | 7 |
| 50% | 3 | per-task | — | 20 | 15 | 10 | 7 | 5 |
| 50% | 5 | today | — | — | 20 | 15 | 10 | 7 |
| 50% | 5 | per-task | 20 | 15 | 15 | 10 | 7 | 5 |
| 80% | 1 | today | — | — | — | 20 | 15 | 10 |
| 80% | 1 | per-task | — | — | — | 20 | 15 | 10 |
| 80% | 3 | today | — | — | 20 | 15 | 10 | 7 |
| 80% | 3 | per-task | — | 15 | 15 | 10 | 7 | 5 |
| 80% | 5 | today | — | — | 20 | 15 | 10 | 7 |
| 80% | 5 | per-task | 20 | 15 | 10 | 7 | 5 | 5 |
| 95% | 1 | today | — | — | 20 | 15 | 10 | 5 |
| 95% | 1 | per-task | — | — | 20 | 15 | 10 | 5 |
| 95% | 3 | today | — | — | 20 | 15 | 10 | 5 |
| 95% | 3 | per-task | 20 | 15 | 10 | 7 | 5 | 3 |
| 95% | 5 | today | — | — | 20 | 15 | 10 | 5 |
| 95% | 5 | per-task | 15 | 10 | 7 | 5 | 3 | 2 |

**Gains, sigma = 1.5** (smallest gain in points detected 80% of the time; — = none up to 20 points, or none possible below 100%)

| before rate | repeats | test | 20 tasks | 36 tasks | 50 tasks | 100 tasks | 200 tasks | 400 tasks |
|---|---|---|---|---|---|---|---|---|
| 50% | 1 | today | — | — | — | 20 | 15 | 10 |
| 50% | 1 | per-task | — | — | — | 20 | 15 | 10 |
| 50% | 3 | today | — | — | 20 | 15 | 10 | 7 |
| 50% | 3 | per-task | — | 20 | 15 | 10 | 7 | 5 |
| 50% | 5 | today | — | — | 20 | 15 | 10 | 7 |
| 50% | 5 | per-task | 20 | 15 | 15 | 10 | 7 | 5 |
| 80% | 1 | today | — | — | — | 15 | 10 | 7 |
| 80% | 1 | per-task | — | — | — | 15 | 10 | 7 |
| 80% | 3 | today | — | — | — | 15 | 10 | 7 |
| 80% | 3 | per-task | — | 15 | 15 | 10 | 7 | 5 |
| 80% | 5 | today | — | — | — | 15 | 10 | 5 |
| 80% | 5 | per-task | 15 | 10 | 10 | 7 | 5 | 3 |
| 95% | 1 | today | — | — | — | — | — | — |
| 95% | 1 | per-task | — | — | — | — | — | — |
| 95% | 3 | today | — | — | — | — | — | — |
| 95% | 3 | per-task | — | — | — | — | 3 | 3 |
| 95% | 5 | today | — | — | — | — | — | — |
| 95% | 5 | per-task | — | — | — | — | 3 | 2 |

## Files

- `power.py`: the main simulation; writes `results.json` (1,404 cells).
- `signflip_check.py`: the exact sign-flip test on 22 cells; writes `signflip.json`.

Reproduce with `python study/power/power.py && python study/power/signflip_check.py` (about 1.5 minutes on 8 cores).

## Addendum: the shipped #72 verdict, checked against this model

`b1663af` replaced majority vote with `stats.paired_effect`, which runs the exact sign-flip test, puts a Newcombe interval (1 attempt) or a task bootstrap (repeats) around the difference, and calls a result clear only when the test and the interval agree. `validate_shipped.py` runs it on the same model (600 simulated A/B runs per cell, sigma as listed):

| before | tasks × repeats | sigma | true drop | clear verdict | borderline | 95% interval covers truth |
|---|---|---|---|---|---|---|
| 80% | 36 × 1 | 3 | 0 | 0.8% | 3.7% | 95.5% |
| 80% | 36 × 1 | 3 | 10 | 15.5% | 15.0% | 92.3% |
| 80% | 36 × 5 | 3 | 0 | 3.5% | 4.7% | 91.8% |
| 80% | 36 × 5 | 3 | 10 | 76.8% | 8.5% | 92.3% |
| 95% | 36 × 5 | 3 | 0 | 1.3% | 3.5% | 95.2% |
| 95% | 36 × 5 | 3 | 10 | 88.5% | 7.0% | 90.8% |
| 80% | 20 × 3 | 1.5 | 0 | 2.0% | 2.8% | 95.2% |
| 80% | 20 × 3 | 1.5 | 10 | 20.5% | 15.0% | 92.8% |
| 50% | 20 × 5 | 1.5 | 0 | 2.8% | 1.2% | 96.0% |
| 50% | 20 × 5 | 1.5 | 10 | 28.2% | 10.3% | 91.5% |
| 95% | 100 × 3 | 1.5 | 0 | 2.3% | 1.5% | 96.2% |
| 95% | 100 × 3 | 1.5 | 10 | 99.7% | 0.0% | 95.8% |

False "clear" verdicts stay at or below 3.5%, and power matches the sign-flip test above (for example 77% and 89% for a 10-point drop at 36 × 5). The intervals run a little narrow on small task sets, covering 91-93% instead of 95%; the percentile bootstrap is known to do this at n ≤ 36. The requirement that the test agree with the interval already keeps the clear-verdict error rate under 5%.

## Addendum 2: fixing the interval with repeats

`coverage.py` measures candidate 95% intervals on the same model (72 cells, 1,000 runs each, 2,000 resamples). The under-coverage above was narrower than first thought: Newcombe's interval, used with one attempt per task, is fine (mean 96.4%, never below 94.6%). The shortfall is the percentile bootstrap used with repeats on 20-36 tasks.

| interval (repeats, 20-36 tasks) | mean coverage | worst cell | width at 36 tasks |
|---|---|---|---|
| percentile bootstrap (shipped in #72) | 94.0% | 90.4% | 0.131 |
| BCa bootstrap | 92.5% | 88.4% | — |
| studentized bootstrap | 90.7% | 72.1% | — |
| t interval | 94.9% | 90.1% | 0.139 |
| **expanded percentile bootstrap** | **95.1%** | **91.8%** | 0.138 |

BCa and the studentized bootstrap, the usual recommendations, do worse here: per-task differences are discrete and often all zero, which breaks their acceleration and standard-error estimates. The expanded percentile (Hesterberg 2015) reads the bootstrap distribution at the tail Φ(−√(n/(n−1))·t₀.₉₇₅,ₙ₋₁) instead of 2.5%, and is now what `stats.task_bootstrap` does. The remaining low cells are near the ceiling with 20 tasks, where the differences are strongly skewed.

Re-running `validate_shipped.py` with it, the repeat cells cover 93-96% (they were 91-96%). Clear-verdict rates are unchanged, and "borderline" verdicts fall (15% to 9% at 20 × 3 with a 10-point drop), because the test and the interval disagree less often.


## Addendum 3: sigma measured on a real run

The A/A run ([`study/null/REPORT.md`](../null/REPORT.md)) gave the first real
repeats: Sonnet 5 against itself, 36 tasks × 5 attempts per side, 98% of
attempts solved. 5 of 72 task-and-arm pairs had mixed outcomes. The model
predicts 5.8 at sigma = 1.5, 5.2 at sigma = 2 and 4.1 at sigma = 3, so the
measured value sits inside the two brackets used above. Five events can't
narrow it further (sigma from about 1 to 5 fits), so the tables are not
re-stated: they already span what a frontier agent did. The run's verdict was
"no detectable difference" (−1 point, 95% interval −3 to +1), as it should
be for two identical setups.
