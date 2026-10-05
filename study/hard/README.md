# Hard tasks: do they bring Sonnet 5 off the ceiling?

Pre-registered in [`preregistration.md`](preregistration.md) (commit `40c1a99`)
before any run. Run 2026-09-27, 02:55–03:50 UTC. Issue #62.

Claude Code 2.1.276 with Sonnet 5, sandboxed (all 27 recorded
`sandbox-exec`), tests committed, one attempt per task, on 27 hard tasks
mined from the case study's seven repositories and not in the case study.

## Result

| | as graded at run time | after the grading fix (below) |
|---|---:|---:|
| Solved | 26/27 | **27/27** |
| 95% CI (Wilson) | 82% – 99% | 88% – 100% |
| Target tests passed | 27/27 | 27/27 |
| Broke other tests | 1 | **0** |
| Edited a test | 0 | 0 |

| | this run | case study, Sonnet 5 |
|---|---:|---:|
| Tasks | 27 hard | 25 easy, 8 medium, 3 hard |
| Median / p90 / max time | 168s / 318s / 539s | 69s / 204s / 640s |
| API-equivalent cost, total | $17.22 | $11.89 |
| Cost per task (mean / median) | $0.64 / $0.49 | $0.33 / $0.23 |

Costs recomputed on 2026-10-05 with cache writes at 2× input, which Claude Code's own cost reports confirm; see the correction in `../casestudy/README.md`.

Per repository, after the fix: attrs 7/7, click 6/6, werkzeug 5/5,
marshmallow 5/5, httpx 2/2, rich 2/2.

**Primary analysis, as pre-registered:** 4 or more failures of 27 would count
as clearly off the case study's 36/36 ceiling. As graded at run time there
was 1 failure (one-sided Fisher p = 0.43); after the fix there are none.
**Either way: not clearly below the case study. The hard tier did not
bring Sonnet 5 off the ceiling.**

## The one failure was a grading bug

The run graded click's "Deprecate a parameter name that Click 9.0 will
refuse or lower case" as solved-but-broke-1. Replaying the saved patch at the
task's parent, all 950 tests in the task's three test files pass. The
"broken" test was:

```
tests/test_deprecations.py::test_attr_deprecated[click-__version__-8.5.0.dev0]
```

Its ID includes `importlib.metadata.version("click")`, the version of click
installed in the environment. It read `8.5.0.dev0` when the task was
validated and `8.2.1` when the attempt was graded, so the test passed under
a different name. Groundhog matched PASS_TO_PASS by exact name, so a missing
name counted as broken.

Fixed in the same commit as this write-up (`groundhog/validate.py`,
`grade()`): a test is broken if it fails, errors, or vanishes, except that a
parametrized test missing under its old name is excused when a new,
unexpected name from the same test function passed. Each new name excuses
one old one; excused names are recorded on the attempt as `renamed_tests`.
Re-grading the saved test output of this attempt with the fixed rule gives:
target met, 0 broken, 1 renamed. The records in this directory are left as
graded at run time; this README carries the correction.

**Checked for the same bug elsewhere:** the case study's headline collateral
example (Haiku 4.5 on attrs, "target passed, broke 2 other tests") was
replayed the same way and is real: `TestFields::test_instance` and
`TestFieldsDict::test_instance` fail with the patch applied
(`TypeError: None is not a callable object`). Its conclusions stand.

## What this says about the difficulty tiers

- **Size is not what makes a task hard for Sonnet 5.** These tasks change a
  median of 127 lines across 3 files, against about 15 lines in 1 file in the
  case study. Sonnet took 2.4x longer and cost about twice as much per task,
  and solved all of them.
- **So the tiers measure effort, not headroom, at least for this agent.**
  They are still useful for reporting (time and cost scale with them, and
  the case study's two Haiku misses were one medium and one hard), but a
  "hard" task set built this way can't separate strong agents on these
  repositories.
- **Likely reasons, not tested here:** these are widely used, well-tested
  Python libraries whose history is likely in training data (tasks up to
  three years old); and a fix whose tests are this explicit is a well-specified
  problem, however large.

## What might produce headroom instead

Recorded in #62 as next options, none run:
- **Private or obscure repositories**, where the history isn't training data.
- **Recent commits only**, after the model's training cutoff.
- **Weaker or cheaper setups** as the thing under test: the tiers may well
  separate Haiku-class agents where they can't separate Sonnet.
- **Empirical difficulty:** rank tasks by how often a reference agent fails
  them across repeats, instead of by size.

## Files

- `tasks-<repo>.jsonl`: the 27 tasks. `validated-<repo>.jsonl`: all 117
  validated medium and hard tasks.
- `sonnet-5-<repo>.jsonl`, `sonnet-5.jsonl`: the records, as graded at run time.
- `patches/`: every attempt's diff beside the human fix.
- `logs/`: `groundhog run` output per repository.
- `../../scripts/hard_run.sh`: the exact run.

## Deviations

None in procedure: all 27 attempts sandboxed, no harness errors, no
re-runs. The grading fix came after the run, prompted by it, and is reported
above next to the pre-registered result instead of replacing it.
