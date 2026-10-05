# The statistics behind `ab` and `compare`

What the verdict tests, what it can and can't detect, and how `--plan` sizes a
run. The evidence for all of it is in [study/power/](../study/power/README.md).

## The test

Each task contributes its solve fraction on each side (2/3 with three
attempts, not a majority vote), and the verdict is an exact paired sign-flip
test on the per-task differences. With one attempt per task it is exactly
McNemar's test. The difference comes with a 95% interval, Newcombe's paired
score interval for one attempt per task and otherwise an expanded percentile
bootstrap over tasks that keeps each task's repeats together. The plain
percentile bootstrap covered only about 94% on 20-36 tasks; the expanded
version (Hesterberg 2015) brings that to 95% (`study/power/coverage.py`). A difference is called clear only
when the test and the interval agree (#72).

In simulation this keeps false "clear" verdicts at or below 3.5%. Majority
vote, which `ab` used before 0.3, threw repeats away: at 36 tasks × 5 attempts
and a 95% baseline it caught a 10-point drop 10% of the time; the per-task test
catches it about 90% of the time.

## What a run could have detected

Every verdict that isn't a clear difference also says the smallest change the
run would have caught 80% of the time. That is the paired sample-size formula
of Connor (1987) solved for the effect:

    n = (z₀.₉₇₅ · √(V + E²) + z₀.₈ · √V)² / E²

where E is the change in solve rate and V the variance of the per-task
differences under it. V is measured from the run, but never taken below the
least any change of size E can produce, |E|(1−|E|)/R with R attempts per task.
Without that floor, a run that happened to show no noise would claim it could
see anything.

With repeats, V splits into how much tasks really differ (between) and attempt
luck (within, estimated from tasks whose attempts disagree). Only luck shrinks
with more attempts, V(R) = between + within / R, which is how the verdict and
`--plan` predict what more repeats would buy.

The formula is a normal approximation. Across the 1,296 simulated cells in
`study/power/formula-check.json` it is off by 1.8 points of power on average.
Where it predicts 70-90% power, it never overstates the simulated per-task test
by more than 0.2 points and understates it by 5 on average; the exact sign-flip
test runs about 3-5 points below the per-task t-test, so the two roughly cancel.

Rough sizes (80% power, from the simulation in study/power at 80-95% baselines):

| tasks × attempts | smallest detectable drop |
|---|---|
| 36 × 1 | ~20 points |
| 36 × 5 | ~10 points |
| 100 × 3 | ~5-10 points |
| 200 × 5 | ~3-5 points |

Near the ceiling, improvements can't be measured at all: an agent at 95% can
gain at most 5 points. For a strong agent, `ab` is a regression check.

## `--plan`

`ab --plan` runs a pilot (`--pilot-tasks 6`, `--pilot-repeats 2`, a seeded
random subset), estimates between and within from it, and prints the tasks
needed at 1, 2, 3 and 5 attempts to detect `--min-effect` points, with agent
time from the pilot's median attempt and cost when the agent records it. It
suggests the design with the fewest attempts that fits the tasks you have, or
says that none does. The pilot's results stay in `<out>/plan/` and never count
toward the real run. Six tasks give rough numbers; more pilot tasks firm them up.

## Choosing tasks

`--sample N --seed S` takes a reproducible random subset (the same seed picks
the same tasks whatever order the file is in), the same as `run --sample`.
`--limit N` takes the first N tasks, which are not random, so prefer `--sample`
whenever the subset is meant to stand for the whole.

## Not done: stopping early

`--until-decided`, which would add tasks until the answer is clear, is not
built. Checking after every task and stopping at the first p < 0.05 inflates
false positives well past 5%, so it needs a sequential method
(group-sequential alpha spending, or an always-valid p-value) and its own
simulation showing false positives stay at 5%. Until that exists, size the run
with `--plan` and run it once.
