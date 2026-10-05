# Pre-registration: an A/A run of `groundhog ab` (Sonnet 5 against itself)

Written 2026-10-05, **before any run**, committed with the run script.

## Why

`study/power/` sized what `ab` can detect using a model whose key parameter,
how often the same agent's attempts on the same task disagree ("luck"), was
never measured: no Groundhog run has repeated attempts. Every power number
and every "this run reliably detects only..." line rests on two brackets
(sigma = 1.5 and 3). Nor has any real run checked that `ab` says "no
difference" when there is none. This run does both, with real agents.

## Design

- **Both arms are the same setup**: Claude Code 2.1.276, `claude-sonnet-5`,
  the case study's flags (`scripts/casestudy_run.sh`) plus
  `--output-format json` so cost is read from the agent, `--sandbox required`,
  tests committed (the 0.3 default), `--timeout 300 --agent-timeout 900`.
- `ab` refuses two identical commands, so the second arm's command is prefixed
  with `env GROUNDHOG_ARM=b`, which sets a variable that `env -i` immediately
  clears. The two arms run the same program with the same environment.
- **Tasks**: the 36 case-study tasks (`study/casestudy/tasks-*.jsonl`, 7 repos,
  clones in `~/src`), so the result is comparable with the case study and the
  Sonnet committed run (36/36).
- **5 attempts per task per arm**: 360 attempts. `ab` alternates which arm goes
  first on each task. One `ab` run per repo, in the case study's three lanes,
  labels `sonnet-a` and `sonnet-b`, results in `study/null/<repo>/`.
- No other changes. Groundhog at the commit that adds this file.

## Analysis

**Primary: the verdict.** The pooled comparison of all 36 tasks
(`groundhog compare` on the concatenated arm files, `--min-effect 10`). The
expected verdict is not "clearly better/worse": the shipped verdict's false
positive rate is at most 3.5% in simulation. A clear verdict would be reported
as either a false positive or evidence that something differs between arms
(order, machine load), and investigated, not explained away.

**Secondary: luck.** Over the 72 task-and-arm pairs, the share whose 5
attempts disagree, and the within-task variance `stats.noise` estimates.
Predicted from the power model:

| solve rate | sigma 1.5 | sigma 3 | sigma 5 |
|---|---|---|---|
| 95% | 13.2 of 72 | 9.0 | 5.9 |
| 97% | 8.7 | 5.9 | 3.9 |
| 99% | 3.3 | 2.4 | 1.5 |

The solve rate is expected at 95-100% (36/36 and 35/36 before). The result
says which sigma, if either, fits a frontier agent on these tasks. The power
tables in `study/power/README.md` are then re-stated at the measured value.

**Also reported:** the "reliably detects only..." line `ab` prints, every
per-repo verdict (small n, for completeness), API-equivalent cost and agent
time per arm as the agent reported them, test edits (expected 0) and
breakage.

## Rules fixed in advance

- An attempt that fails because Claude Code hit a usage or rate limit (its own
  error output says so) is a failed measurement, not a failed task. Those
  records are removed and re-run with `--resume`, and their number is
  reported. Any other failure, timeouts included, counts as a failure.
- If usage limits stop the run partway, it resumes later with the same
  command; the time gap is reported.
- Whatever the result, it is reported, including a false positive.

## Deviation, 2026-10-05 (written before the restart)

The first launch (04:15 UTC, from the shared working tree at `bd66f50`) ran
`python3 -m groundhog` from a checkout that two sessions were editing. Within
about 30 minutes the code running each attempt had picked up uncommitted and
newly pulled changes (#84 toolsets, #78 behaviour metrics). Grading, the
sandbox, test-tamper checks and the agent command did not change, but the
harness was no longer the pre-registered one, so the run was stopped at 37
attempts (36 solved, $9.70 API-equivalent) and three in-flight agents were
killed before they reported.

Those 37 attempts are kept in `study/null/aborted/` and reported, but not
pooled with the restart. The restart runs the same script, unchanged, from a
separate git worktree pinned at `bd66f50`, so nothing can change under it.
Everything above this section stands as written.
