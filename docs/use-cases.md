# What Groundhog is for

Groundhog is regression tests for your AI coding agent, built from your own git
history. It turns recent commits into verified tasks, so you can change the
model, the prompt or the tools and find out whether the agent got better or
worse on *your* code. The other uses below come from the same capability. They
are listed roughly by how well the tool serves them today: the honest version,
not the pitch.

---

## 1. Regression testing your agent setup: the main job

You changed a system prompt, upgraded a model, added an MCP server, edited your
`CLAUDE.md`. Did that help or hurt?

`groundhog ab` answers it in one command: same pinned tasks, two setups, a
paired McNemar test, Wilson intervals, the behaviour behind the numbers (tests
broken, tests edited, time) and the tasks that flipped. It does not count
"passed the target test but broke something else" as a win. This is the use
case built to be run repeatedly, before every change and in CI with
`--fail-on-regression`.

The case study ([`study/casestudy/`](../study/casestudy/)) is this workflow on
36 tasks: Claude Code with Sonnet 5 against Haiku 4.5.

---

## 2. "Can we trust agents on our codebase?": a single run

A team deciding whether to let an agent open pull requests has little to go on
but a leaderboard about Django internals. One `groundhog bench` run gives a
solve rate on your own recent commits.

**Why a public leaderboard cannot answer this.** Across 122 SWE-bench submissions
and 7 repositories, model *ranking* barely moves between repos (Spearman 0.86),
but the same model's *pass rate* swings a median of 36 points. "75% on SWE-bench"
tells you little about what share of *your* tasks get closed. See
[`analysis/divergence.py`](../analysis/divergence.py).

**What it does not tell you** is the fraction of your real backlog an agent could
handle. Groundhog's tasks are single commits that changed source and tests
together, 3–200 lines, at most 5 files, which excludes features, refactors,
multi-commit work and every bug fixed without a regression test. Read a solve
rate as a comparable index, not a forecast.

---

## 3. Harness and prompt research: works, with caveats

Hold the task set fixed, change one thing about the agent, measure the delta.
Tool naming, tool descriptions, turn limits, retrieval strategy, context layout.

Objective scoring and uncontaminated tasks make this a better substrate than most
hand-rolled harnesses, and `--repeats`, paired tests and per-attempt tool
instrumentation are built in. **The limit is task count:** a few dozen tasks only
detects large effects. Something subtle like a naming effect needs 150–300
tasks across several repositories. See [research.md](research.md).

---

## 4. Evaluating on private code — works today, undersold

No public benchmark can evaluate code you are not allowed to send anywhere.
Groundhog runs locally, needs no Docker, and with a local model via Ollama
nothing leaves the machine at all. For regulated or proprietary codebases this is
the only option that exists.

---

## 5. Model selection — mostly answered elsewhere

The original pitch, and largely wrong. Ranking transfers between repos, so the
public leaderboard usually picks correctly. Use Groundhog for this only when
models are close enough that 36 points of repo-specific variance could decide it.

We tested our own premise and it did not hold. It is documented rather than
buried.

---

## 6. Training data generation — use something else

Validated fail-to-pass tasks are exactly what SWE-agent training pipelines want,
and an exporter to SWE-bench format would be a small, welcome contribution.

But if generating training data at scale is your goal,
[SWE-smith](https://github.com/SWE-bench/SWE-smith),
[SWE-bench-Live](https://github.com/microsoft/SWE-bench-Live) and
[SWE-Factory](https://github.com/DeepSoftwareAnalytics/swe-factory) are built for
it and better at it. Groundhog optimises for a laptop and a decision, not a
cluster and a dataset.

---

## Where it is weakest

**Environment setup is inferred, not guaranteed.** Zero-config works on the
five repos tested so far. Native extensions, service dependencies and unusual
build systems will still need manual flags.

**Python, Go and JavaScript are validated; others are not.** Rust is parser-tested
only ([#31](https://github.com/scalingthoughts/groundhog/issues/31)); Java, Ruby
and C# are not supported yet. See the language table in the README.

**Tests are a proxy for correctness.** A model can make tests pass in ways a
reviewer would reject.
