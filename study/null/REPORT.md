# Result: an A/A run of `groundhog ab` (Sonnet 5 against itself)

Pre-registration: [`preregistration.md`](preregistration.md), committed before
the run (`bd66f50`). Run from a worktree pinned at that commit, Claude Code
2.1.276, `claude-sonnet-5`, 36 case-study tasks × 5 attempts per arm, 360
attempts. Script: [`scripts/null_run.sh`](../../scripts/null_run.sh). Written
2026-12-04.

## Summary

- **The verdict was right.** Two identical setups, and `ab` said "no
  detectable difference" (p = 0.63), difference −1 point, 95% interval −3 to
  +1. No per-repo run gave a clear verdict either.
- **Luck is small and the power model's brackets cover it.** 5 of 72
  task-and-arm pairs had attempts that disagreed. The power model predicts 4.1
  to 5.8 at this solve rate for sigma 3 to 1.5, so the measured value sits
  inside the brackets `study/power/` already used. The power tables stand.
- **One secondary measure raised a false alarm.** Mean agent minutes per task
  were flagged as different (+0.6 minutes, Holm-corrected) between two
  identical setups. Time is heavy-tailed: a handful of 900-second timeouts
  decide the mean. Read time differences in `compare`'s behaviour table as
  descriptive until this is fixed ([#88](https://github.com/scalingthoughts/groundhog/issues/88)).
- **It also found a contradictory line in `compare`.** With repeats, a note
  counted differing tasks by majority vote ("Only 1 tasks differ") right under
  the sign-flip line counting them by solve fraction ("4 of 36 tasks
  differ"). Fixed alongside this report: the majority-vote note now shows only
  for single-attempt runs.

## Primary: the verdict

`groundhog compare` on all 36 tasks, both arms' files concatenated
([`pooled-compare.txt`](pooled-compare.txt)):

| | sonnet-a | sonnet-b |
|---|---|---|
| attempts solved | 177/180 (98%) | 175/180 (97%) |
| tasks solved by majority | 36/36 | 35/36 |
| tasks whose solve fraction differs | 4 of 36 | |
| verdict | no detectable difference, p = 0.625 | |
| difference (b − a) | −1 point, 95% interval −3 to +1 | |
| what the run could detect | changes of about 5 points or more | |

The pre-registered expectation was "not clearly better or worse", and that is
what came out. One run can't confirm the false-positive rate (simulated at
3.5% or less), but a clear verdict here would have been a red flag.

Per repo (each `study/null/<repo>/compare.txt`), every verdict was "no
difference" or "solved exactly the same tasks". With 1 to 9 tasks per repo,
these say little on their own.

## Secondary: luck

| task-and-arm pairs with mixed outcomes | observed | predicted, sigma 1.5 | sigma 2 | sigma 3 |
|---|---|---|---|---|
| out of 72, at a 98% solve rate | **5** | 5.8 | 5.2 | 4.1 |

The five, with what the failing attempts did:

| arm | repo | task | solved | failures |
|---|---|---|---|---|
| a | click | Refactor pager stream handling | 4/5 | timed out |
| a | jinja | test on trio, fix all missing aclose | 3/5 | timed out ×2 |
| b | httpx | Review urlescape percent-safe set | 4/5 | timed out |
| b | httpx | Review URL percent escaping sets | 4/5 | timed out |
| b | jinja | test on trio, fix all missing aclose | 2/5 | timed out ×3 |

Every failure was a timeout at the 900-second agent limit. None was a wrong
patch, a broken test or a test edit. `stats.noise` puts the within-task
variance at 0.033 and the between-task variance at 0: at this solve rate,
almost everything that differs is luck on a few long tasks.

Five events can't pin sigma down: anything from about 1 to 5 fits. What the
run does show is that a frontier agent on these tasks is not outside the
brackets the power analysis assumed, so the "reliably detects only..." lines
`ab` prints don't need a correction. At 98%, there is also almost no room for
any setup to look better. The case study's warning, that a strong agent on
easy tasks can show a drop but not a gain, holds.

## Also reported

| | sonnet-a | sonnet-b |
|---|---|---|
| broke other tests | 1/180 | 0/180 |
| edited a test | 0 | 0 |
| timed out (900 s) | 4 | 8 |
| median time per attempt | 66 s | 69 s |
| p90 time | 246 s | 433 s |
| cost the agent reported | $48.12 (176 attempts) | $48.71 (172 attempts) |
| attempts with no reported cost | 4 (timeouts) | 8 (timeouts) |

Cost is Claude Code's own `total_cost_usd`, which `fea8cb4` showed matches
the token counts at the correct cache-write price, so no recomputation is
needed. The 12 timed-out attempts reported nothing. This run used
`--output-format json`, which doesn't stream usage, so #83's lower-bound
recovery can't apply to them. Total known spend: **$96.83**, plus $9.70 for
the set-aside first launch (below).

**The time flag.** `compare` marked "minutes" as different (+0.6, interval
+0.3 to +1.1). The two arms run the same command, take turns task by task, and
have the same median time (66 s against 69 s). The mean differs because arm b
drew 8 of the 12 timeouts. A paired mean over 36 tasks treats a 900-second
timeout like any other value, so a few of them make a difference look
significant. This is a false positive in a secondary measure, reported as
found. Until it is fixed, time differences in the behaviour table need the
median and p90 beside them.

## Deviations

- **The first launch drifted** because it ran from the shared working tree,
  which another session was changing. It was stopped after 37 attempts
  ($9.70) and restarted from a pinned worktree. Those attempts are kept in
  [`aborted/`](aborted/) and not counted. See the deviation note in the
  pre-registration.
- **The attrs lane paused for about 40 hours** between its first and last
  attempts. No attempt was affected: the longest attrs attempt took 904
  seconds, and there was no usage-limit or rate-limit error anywhere in the
  run. The cause wasn't recorded, and the machine sleeping is the likely one.
- **No attempt hit a usage limit**, so nothing was removed and re-run.

## Files

- `<repo>/sonnet-a.jsonl`, `sonnet-b.jsonl`: every attempt.
- `<repo>/compare.txt`, `compare.json`, `patches/`, `logs/`: as `ab` writes them.
- `pooled-compare.txt`: the primary analysis above.
- `driver.log`, `run-started.txt`, `logs/`: the run's own record.
