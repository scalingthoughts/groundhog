# Pre-registration: do harder tasks bring Sonnet 5 off the ceiling?

Written 2026-09-27, **before any agent run**, committed with the task files
and the run script. Issue #62.

## Question

In the case study, Claude Code with Sonnet 5 solved 36/36. At the ceiling a
task set can show a drop but never an improvement, and can't separate two
strong setups. The case-study tasks were 25 easy, 8 medium and 3 hard by the
difficulty score added in 1cbee94. **Does a set of hard tasks, mined the same
way from the same repositories, bring Sonnet 5 clearly below 100%?**

## Tasks (27, fixed now)

`mine --min-difficulty medium --since "3 years ago" --limit 2000` on the same
seven clones as the case study (same HEADs), then `validate --stability 2`:
200 candidates, 117 valid (87 medium, 30 hard). Of the 30 hard, 3 are already
in the case study and are excluded, leaving **27 hard tasks**:
click 6, attrs 7, werkzeug 5, marshmallow 5, httpx 2, rich 2, jinja 0.
Files: `study/hard/tasks-<repo>.jsonl`. Task-set hash `55240d6f24c31579`
(sha256 of the sorted fix SHAs). All validated tasks, medium included, are in
`study/hard/validated-<repo>.jsonl` for later runs.

"Hard" means 4 or more points on the score in `groundhog/mine.py`
(`difficulty()`): median 127 changed source lines across 3 files, against
about 15 lines in 1 file for the case study.

| repo | upstream | HEAD |
|---|---|---|
| click | pallets/click | `06b2a6787411` |
| httpx | encode/httpx | `b5addb64f016` |
| werkzeug | pallets/werkzeug | `671537e0e5c7` |
| attrs | python-attrs/attrs | `8f767776326f` |
| marshmallow | marshmallow-code/marshmallow | `7f0792bd7a06` |
| rich | Textualize/rich | `9d8f9a372cc5` |

Harness: Groundhog at `1cbee944e8ec`.

## Agent

Exactly the case study's Sonnet arm, plus `--commit-tests`: Claude Code
2.1.276, `claude -p {prompt} --permission-mode bypassPermissions --model
claude-sonnet-5 --disallowedTools WebFetch WebSearch`, clean environment,
`--sandbox required`, `--agent-timeout 900`, test `--timeout 300`. One
attempt per task. A harness error is re-run once; an agent timeout is a
failure.

## Primary analysis

Solved out of 27, with a Wilson interval, against the case study's Sonnet
arm (36/36): one-sided Fisher exact test at alpha = 0.05.

Decided now: **4 or more failures** (23/27 or lower) is "clearly off the
ceiling" (p = 0.030 at 4 failures; 3 failures gives p = 0.074). Fewer than 4
is reported as "not clearly below the case study on 27 tasks".

## Secondary, descriptive

- Target-tests-only rate against the true rate, broken tests, test edits.
- Per repository.
- Median and p90 time, API-equivalent cost per task from Claude Code's
  session logs (priced as in the case study).
- The transcripts of every failure, read for what went wrong.

## Caveats stated now

- The difficulty score was written after seeing the case-study tasks. This
  run is the first on tasks the score was not fitted to.
- Unpaired comparison: different tasks, different lengths. It asks whether
  this set leaves room to measure, not whether hard tasks cause failures.
- Older commits: some hard tasks are up to three years old, so more of the
  code is likely to be in training data than in the case study.
