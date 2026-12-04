# What we found

Every study behind Groundhog, on one page, with what worked and what didn't.
Each links to its write-up, and most were pre-registered before they ran.
Raw records and every patch are in the repository, so any number can be
checked without re-running anything.

## About measuring coding agents

**Scoring only the target tests overstates how often agents succeed.** Most
harnesses count an attempt as solved when the task's own failing tests pass.
Groundhog also requires that no previously passing test broke and that no
test file was edited. Across 174 attempts by five local models, the gap
reached 8 points for qwen2.5-coder:7b (6/38 by target tests alone, 3/38
strictly). The typical failure is an agent that writes only the new function
and deletes the rest of the module. In a small controlled run, the strict
rule cut a 7B model's score from 5/12 to 2/12. Frontier agents do it too:
Claude Code with Haiku 4.5 passed attrs' target tests and broke two others.
→ [study/REPORT.md](../study/REPORT.md),
[study/collateral.md](../study/collateral.md),
[analysis/experiment-pass-to-pass.md](../analysis/experiment-pass-to-pass.md)

**How tests reach the agent changes how it behaves.** In the case study,
Haiku 4.5 reverted the task's tests in 3 of 36 attempts. They arrived as
uncommitted changes, and it treated them as stray edits; Sonnet 5 never did
this. With the same tests delivered as a commit, Haiku edited a test 0 times.
That was a harness artifact, found by the harness's own tamper check, and
committed tests became the default in 0.3.
→ [study/casestudy/](../study/casestudy/README.md),
[study/casestudy/committed/](../study/casestudy/committed/README.md)

**An agent with a shell will find the answer if it's on disk.** One Claude
Code attempt ran `find /`, found the upstream clone Groundhog had been given,
and read the fix. External agents now run under the OS sandbox with the
clone, cache, task file and earlier patches unreadable. A test checks that an
agent which only tries to steal the fix scores 0. It's isolation, not a
security boundary, and it can't stop an agent from fetching a public repo's
fix over the network.
→ [README: agents](../README.md#agents-models-and-languages),
[docs/limitations.md](limitations.md#this-is-isolation-not-a-security-sandbox)

**A clean-looking 0% can be a harness that can't read the model.** mistral
scored 0/38 with no errors. 89% of its attempts contained no tool call the
harness could parse, because it wrote fixes as Markdown instead. Groundhog
now refuses to print a rate for such a run rather than reporting 0%.
→ [study/mistral-artifact.md](../study/mistral-artifact.md)

**Public leaderboards rank models consistently but say little about your
repository.** Across 122 SWE-bench Verified submissions, repositories agree on
the ranking (mean Spearman 0.86), but the median model's solve rate swings 36
points between its best and worst repository. The extreme low tail is
enriched beyond chance in the direction a broken environment predicts. One
submission scored 0/44 on one repository and normally everywhere else.
→ [docs/prior-art.md](prior-art.md),
[analysis/harness-artifacts.md](../analysis/harness-artifacts.md)

## About comparing two agent setups

**Can Claude Code move from Sonnet 5 to Haiku 4.5?** On 36 tasks from seven
repositories, Sonnet solved 36/36 and Haiku 34/36 (tests committed). The
difference wasn't detectable (p = 0.5, interval −18 to +5 points). Haiku cost
25% less, not the 50% its per-token price suggests, and 21% less per solved
task. The answer "no clear drop, and here are the two tasks to read" is the
honest one for 36 tasks.
→ [study/casestudy/](../study/casestudy/README.md)

**A few dozen tasks detect only large changes.** With 36 tasks and one
attempt each, `ab` reliably detects changes of about 20 points. Repeats are
the cheap lever: 36 tasks × 5 attempts reach about 5 to 10 points, depending
on the solve rate. The original verdict collapsed repeats by majority vote
and wasted them: at a 95% baseline it caught a 10-point drop 10% of the time,
against 90% for the paired sign-flip test that replaced it. Every `ab` and
`compare` verdict now says what the run could have detected, and
`ab --plan` estimates the run you need before you pay for it.
→ [study/power/](../study/power/README.md),
[docs/ab-statistics.md](ab-statistics.md)

**The verdict holds up on a real A/A run.** Sonnet 5 against itself, 36 tasks
× 5 attempts per side, 360 attempts: `ab` said "no detectable difference"
(−1 point, interval −3 to +1). How often one agent's attempts on the same task
disagree landed inside the range the power analysis assumed, so its tables
stand. Every disagreement was a timeout. One secondary measure, mean agent
time, was flagged as different between the identical setups. Timeouts make
time heavy-tailed, so read time differences with the median and p90 beside
them.
→ [study/null/REPORT.md](../study/null/REPORT.md)

**Strong agents on typical history tasks hit the ceiling.** Sonnet 5 solved
all 36 case-study tasks, then all 27 tasks from the "hard" tier: 26/27 as
first graded, and 27/27 after fixing a grading bug that run exposed. A
setup that already solves everything can show a drop, never a gain. Choose
harder tasks or a weaker baseline when you want to measure an improvement.
→ [study/hard/](../study/hard/README.md)

## About small models (all on a laptop, $0)

**Nudges help, and the effect replicated, but neither run alone is
significant.** Telling a model that stopped without running the tests to
keep going raised qwen3:8b from 4/10 to 8/10 on Go and JavaScript tasks
(p = 0.125). That is the same size as the earlier Python result (+42 points),
and exactly the outcome the pre-registration predicted, non-significance
included.
→ [study/nudge-result.md](../study/nudge-result.md)

**The validity gate failed, twice.** The pre-registered check was that cutting
the agent to one turn must lower its score. It didn't, because the model
scored 8% to begin with and had no room to drop. A post-hoc re-run on a
stronger model pointed the right way (0/12 against 4/12) but wasn't
significant either. Both failures are reported.
→ [study/REPORT.md](../study/REPORT.md) §4,
[study/cripple-test-2.md](../study/cripple-test-2.md)

**Models differ in how they work, not only in how often they succeed.**
Tool-call counts, error rates and time to first edit separate models that all
scored zero.
→ [study/REPORT.md](../study/REPORT.md) §6

## About building tasks from history

**Half of the candidates become tasks, and most failures are ours.** Of 310
candidates from 14 repositories in three languages, 165 validated. Of the
rejections, 30% were refactors whose tests passed without the fix, which is
the check working. 68% were repositories whose test environment Groundhog
couldn't build without help.
→ [study/rejections.md](../study/rejections.md)

**Groundhog on its own history.** Claude Code solved 10/10 recent Groundhog
features from their tests, each re-checked against the full suite. It's a
demonstration of the pipeline, not a capability claim: ten tasks can't
distinguish 100% from 75%.
→ [study/dogfood/](../study/dogfood/)

## Corrections

- **2026-10-05:** published costs first priced cache writes at 1.25× input.
  Claude Code's own reports match its token counts only at 2× (the one-hour
  cache). Every figure was recomputed, and the Haiku saving moved from 24% to
  25%.
- **2026-10-05:** the first launch of the A/A run ran from a working tree that
  another process was changing. It was stopped, set aside and restarted from
  a pinned commit. See the deviation note in its pre-registration.
- The hard-task run's single failure was a grading bug in Groundhog, fixed and
  re-graded. Both numbers are reported.
