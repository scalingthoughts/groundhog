# Pre-registration: Sonnet 5 with the tests committed

Written 2026-10-05, **before any run**, committed with the run script.

## Why

The README's headline pairs Sonnet 5 at 36/36 (the case study's arm, tests
delivered **uncommitted**) with Haiku 4.5 at 34/36 (the committed-tests
variant, tests **committed**). `groundhog compare` now warns when two runs
received their tests differently, and it warns on that very pair. The
committed-tests pre-registration skipped a Sonnet re-run because Sonnet edited
no test in 36 attempts; that is a good reason to expect no change, not a
measurement. This run makes the headline a same-condition comparison.

## Arm

`claude-code:sonnet-5-committed`: exactly the case study's Sonnet arm
(`scripts/casestudy_run.sh`: Claude Code 2.1.276, `claude-sonnet-5`, the same
flags, `--sandbox required`, `--timeout 300 --agent-timeout 900`, the same 36
tasks in `study/casestudy/tasks-*.jsonl` and the same clones) plus
`--commit-tests`, run the way the Haiku committed arm was
(`scripts/casestudy_committed_run.sh`, three lanes). One attempt per task.

One difference cannot be removed: the harness is Groundhog 0.3.0, which
includes the PASS_TO_PASS grading fix (9616944, failures rather than exact
test IDs) made after the case study. Records are graded by the code that runs
them, and the write-up says so.

## Analysis

**Primary.** Sonnet committed vs Haiku committed (34/36), paired on the 36
tasks with `groundhog compare`: the effect, its 95% interval and the exact
paired test. This replaces the README's mixed-condition headline whatever it
shows.

**Secondary.**
1. Sonnet committed vs the case study's Sonnet arm: test edits (expected 0) and
   solves (expected 35-36). A drop of two or more would mean committing tests
   changes Sonnet's behaviour, and that would be the finding.
2. Behaviour table and API-equivalent cost, priced as in the case study.

## Stated in advance

- If Sonnet solves 35-36 with no test edits, the headline becomes
  "Sonnet N/36 vs Haiku 34/36, both with tests committed" and the README,
  case study and blog draft are updated to that pair.
- Whatever the result, it is reported, including if it weakens the headline.
