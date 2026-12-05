# Groundhog

[![tests](https://github.com/scalingthoughts/groundhog/actions/workflows/test.yml/badge.svg)](https://github.com/scalingthoughts/groundhog/actions/workflows/test.yml)
[![python](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![study](https://img.shields.io/badge/study-174%20attempts%2C%20%240-orange)](study/REPORT.md)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

**Change your coding agent without guessing.**

Groundhog turns past bugs and features from your git history into replayable
tests for your coding agent. Switch the model, rewrite the prompt, add a tool
or an MCP server, then run the same real tasks before and after: Groundhog
tells you what got better, what got worse, and what broke.

```
before   Claude Code + Sonnet 5    36 real tasks, 7 repos    36/36 solved
after    Claude Code + Haiku 4.5   the same 36 tasks         34/36 solved

         2 tasks got worse, 0 got better: too few to call a real drop
         attrs: passed its tests, broke 2 others   ← the one to read
         jinja: ran out of time
         Haiku cost 25% less, not the 50% its price suggests
```

That is a real run, not a mock-up, with both setups handed the task's tests
the same way ([`study/casestudy/committed/`](study/casestudy/committed/)).
A fix only counts if the agent didn't fix one thing by breaking another, and
didn't touch the tests. A harness that only checks the task's own tests
would have scored that attrs attempt as solved.

## What you can use it for

1. **Pick a model or agent for your own code.** *Can we move from Sonnet to
   Haiku, or from one agent to another, without losing quality on our
   repository?* `groundhog ab` runs both on the same past tasks from your
   history and reports what each solved and what it cost.
2. **Catch an agent change that breaks things.** A model update, a new system
   prompt or a new tool can quietly make your agent worse on your code.
   `groundhog ab --fail-on-regression` (or `compare` on two saved runs) turns
   that into a CI check.
3. **Get fresh, uncontaminated tasks for an eval study.** `mine` and
   `validate` turn a repository's recent or private history into tasks no
   model has trained on. Scoring is strict, agents are sandboxed away from the
   real fix, and `export` writes the tasks in SWE-bench format for other
   harnesses.

What it is **not** for: fine-tuning a prompt or a CLAUDE.md by a few points.
One repository rarely has enough tasks to detect a small change, and a strong
agent that already solves almost everything leaves no room to show a gain.
`ab` prints the smallest change each run could have detected, and `ab --plan`
estimates it before you spend anything ([`study/power/`](study/power/)).

## What an answer looks like

The question above, *can we switch Claude Code from Sonnet 5 to the cheaper
Haiku 4.5?*, on 36 tasks from seven open-source repositories, with the agent
sandboxed so it can't look up the answer. Here is `groundhog compare`'s
output:

```
              PASS RATE            95% CI
sonnet-5          100%        90% – 100%
haiku-4.5          94%         82% – 98%

PAIRED TEST (McNemar, exact)
  solved by sonnet-5 only:  2
  solved by haiku-4.5 only:  0
  solved by both:  34    neither: 0

  no detectable difference (p = 0.500)
  Difference: haiku-4.5 -6 points against sonnet-5, but the 95% interval, -18 to +5, includes no change.
  With 36 tasks × 1 attempt, this run reliably detects only changes of about 20 points or more; smaller ones can hide in it.

HOW THEY WORKED  per attempt, shared tasks only
                              sonnet-5   haiku-4.5
target tests passed               100%         97%
broke passing tests                 0%          6%
median time                        84s         77s

solved by sonnet-5, not haiku-4.5  (why the other side failed)
  Expose converter as a decorator (#1541)       target passed, broke 2 other test(s)
  test on trio, fix all missing aclose related  timed out
```

In plain words: both setups got the same 34 tasks right, and only two tasks
differ, which isn't enough to tell a real drop from luck. So the answer is
"no clear drop, and here are the two tasks to look at". The statistics sit
underneath (a paired test and intervals, so small differences aren't sold as
results), but the question is yours. The case study also caught a mistake in
Groundhog itself, which a follow-up run confirmed and fixed; the write-up has
both.

## See it in ten seconds

No API key, no network, nothing installed but [uv](https://docs.astral.sh/uv/):

```bash
uvx --from git+https://github.com/scalingthoughts/groundhog groundhog demo
```

That builds a repository with real history, mines tasks from it, rejects a
refactor because its tests passed without the fix, and runs four scripted
agents. One applies the real fix. One applies the fix and breaks another
module. One applies the fix and edits the test. One does nothing. Only the
first scores. Captured output: [examples/demo-output.txt](examples/demo-output.txt).

To keep the `groundhog` command around, see [Install](#install).

## Install

Groundhog is stdlib-only Python (3.10 or newer) with no dependencies. Install
the `groundhog` command from GitHub with [uv](https://docs.astral.sh/uv/) or
pip:

```bash
uv tool install git+https://github.com/scalingthoughts/groundhog
```

```bash
pip install git+https://github.com/scalingthoughts/groundhog
```

Then ask it what this machine can run:

```bash
groundhog doctor
```

`doctor` checks each thing a run may need and says how to get what is
missing:

| what | needed for |
|---|---|
| `git` | everything: tasks are built from history |
| `uv` | optional; much faster test environments for Python repositories |
| `go`, `node`, `cargo` | repositories in those languages |
| an agent CLI (`claude`, `opencode`, `codex`, ...) | `--agent` runs |
| an API key, or [Ollama](https://ollama.com) running | `--models` runs with Groundhog's own loop |
| `sandbox-exec` (macOS, built in) or `bwrap` (Linux) | keeping agents away from the real fix |

Upgrade with `uv tool upgrade groundhog-eval` (the package's name), remove
with `uv tool uninstall groundhog-eval`. Tests run against the repository's
own dependencies, installed into environments cached under
`~/.cache/groundhog`; `groundhog doctor` shows how much space they take.

## Try it on a real repo, no mining

Seven task packs ship with Groundhog: 117 validated tasks from attrs, click,
httpx, jinja, marshmallow, rich and werkzeug. They skip the slow part,
turning history into tasks:

```bash
groundhog packs                                    # what's bundled
groundhog ab --pack attrs-pack --agent claude-code \
    --before "--model claude-sonnet-5" --after "--model claude-haiku-4-5"
```

The repository comes from the pack, and each pack carries the record of how
its tasks were validated. When you want your own code instead, point the same
command at your repo, as below.

## Check a change to your agent

```bash
groundhog doctor                        # what this machine can run

groundhog ab ~/src/myrepo --agent claude-code \
    --before "--model claude-sonnet-5" --after "--model claude-haiku-4-5"
```

That turns your history into tasks (the first time only), runs both setups
on the same tasks, taking turns so neither gets a quieter machine, and ends
with the answer in words (here the case study's results, as `ab` prints them):

```
  [1/36] Expose converter as a decorator (#1541)   claude-sonnet-5 solved  claude-haiku-4-5 failed
  ...
Verdict
  claude-sonnet-5 solved 36/36, claude-haiku-4-5 solved 34/36.
  No clear difference: 2 task(s) got worse and 0 got better, which 36 tasks
  can't tell apart from luck. More tasks or --repeats would settle it.
  Difference: claude-haiku-4-5 -6 points against claude-sonnet-5, but the 95%
  interval, -18 to +5, includes no change.
  With 36 tasks × 1 attempt, this run reliably detects only changes of about
  20 points or more; smaller ones can hide in it.
  ab --plan runs a small pilot and says how many tasks and repeats you'd need.
  Attempts that broke other tests: claude-sonnet-5 0/36, claude-haiku-4-5 2/36 (paired p = 0.50).
  Got worse with claude-haiku-4-5:
    Expose converter as a decorator (#1541)             target passed, broke 2 other test(s)
    test on trio, fix all missing aclose related        timed out
```

**How many tasks?** Fewer than you'd hope can detect much. A few dozen tasks
with one attempt each catch only changes of about 20 points, so the verdict
always says what the run could have seen. To size a run before paying for it:

```bash
groundhog ab ~/src/myrepo --agent claude-code --before ... --after ... \
    --plan --min-effect 10          # pilot: 6 tasks × 2 attempts per side
groundhog ab ~/src/myrepo --agent claude-code --before ... --after ... \
    --repeats 3 --sample 40 --seed 1   # what the plan suggested
```

`--sample N --seed S` takes a reproducible random subset; `--limit N` takes the
first N, which is not random. Repeats are usually the cheaper lever: five
attempts on 36 tasks catch about a 10-point drop. The method and its checks are
in [docs/ab-statistics.md](docs/ab-statistics.md).

`--before` and `--after` are added to the agent's command, so anything the
agent takes on its command line can be the change. `--before-cmd` and
`--after-cmd` take two whole commands instead, for comparing different
agents. Run it again to resume; everything lands in
`.groundhog/<repo>/ab/<task set>/<before>-vs-<after>/`, including every attempt's patch.
If the labels are reused with a different command, task set, sandbox or test
delivery, `ab` refuses rather than pool the two; `--fresh` starts over.
Add `--fail-on-regression` for CI.

Next to the quality verdict, `ab` and `compare` report each side's total
cost, cost per solved task and median and p90 time, and one line putting
the two together ("No detectable quality difference (95% interval -18 to
+5 points); haiku at 21% less per solve"). Cost comes from the agent's own
report: the `claude-code` preset asks for `--output-format stream-json
--verbose` (plain `--output-format json` gives cost but not tool calls), so add
that to a custom `--agent-cmd` running Claude Code. Agents that report
nothing show "unknown", never $0. An attempt killed by the timeout never gets
to report; its cost is rebuilt from the tokens it streamed and shown as a
lower bound (≥), and the cost line only claims what a lower bound allows.

Underneath, it is three commands you can also run yourself:

```bash
groundhog bench ~/src/myrepo --agent claude-code                 # baseline, and the pinned tasks
groundhog run ~/src/myrepo --tasks .groundhog/myrepo/tasks.jsonl \
    --agent-cmd 'claude -p {prompt} --permission-mode bypassPermissions --model claude-haiku-4-5' \
    --models after --out .groundhog/myrepo/after.jsonl
groundhog compare .groundhog/myrepo/results.jsonl .groundhog/myrepo/after.jsonl
```

`bench` does mining, validation, the race and the report in one go, under
`.groundhog/<repo>/`; the second invocation skips straight to the race, and a
URL works anywhere a path does. Pinning `tasks.jsonl` is what makes the
comparison fair: both arms see exactly the same tasks, and `compare` warns if
they did not.

What you can change is whatever your agent command takes: the model, flags,
allowed tools, MCP config, an appended system prompt. To test new
instructions, pass them as a file outside the repository, for example
`--append-system-prompt-file ~/agent-configs/new-rules.md` for Claude Code.
Instruction files *inside* the repository (`CLAUDE.md`, `AGENTS.md`) come
from each task's own commit, like the rest of the code.

Because both runs use the same tasks, `compare` only has to look at the
tasks where the two setups disagree, which is why 30 to 50 tasks are enough
to catch a real regression. It shows what changed in how the agent worked
(tests it broke, tests it edited, time taken, and for Groundhog's own tool
loop, tool calls and errors) and every task that flipped, with why the losing
side failed. On 36 tasks, expect to catch big regressions, not small ones;
`--repeats` runs each task several times when you need more.

### How the agent worked, not only whether it solved

Solve rate is the verdict. Under it, `compare` shows behaviour as secondary
outcomes: tool calls, test runs, turns, re-run commands, packages installed,
files changed that the real fix didn't touch, imports that nothing available
offline provides, and whether an edited test was made easier (assertions or
tests removed, skips added). External agents report these when they stream
their events; the `claude-code` preset does, and keeps each transcript,
gzipped, beside the patch. An agent that streams nothing shows these as
unknown, not zero.

Each measure is paired over tasks with a 95% interval, and p-values are
Holm-corrected across the measures shown. A measure is marked only when its
interval excludes zero and its corrected p stays below 0.05; with fewer than
ten tasks it says "too few to tell". On a few dozen tasks, "tests modified 4%
to 17%" is usually noise, and Groundhog won't flag it.

## Test a CLAUDE.md change

The change people make most often isn't a flag; it's an edit to CLAUDE.md,
AGENTS.md, `.claude/` or a rules file. Give `ab` the paths and two git refs
(or two folders), and keep the command the same:

```bash
groundhog ab ~/src/myrepo --agent claude-code \
    --files CLAUDE.md,.claude --before-files main --after-files my-branch \
    --sample 30 --seed 1
```

Each side's files are laid over every task's workspace before the agent
starts, so the two sides differ only in those files. The tasks are old
commits, and many have their own CLAUDE.md from back then; by default it is
replaced by the side's version, or removed if the side has none
(`--files-policy merge` keeps it instead). The files arrive committed with the
task's tests, are never counted as the agent's edits, and are hashed into
`setups.json`, so changing them and re-running is refused rather than mixed
with the old results. `--files-from PATH` reads the refs from another
repository, which is what you want with `--pack`, where the repo under test is
someone else's project. The sides are named after the refs: `main` vs
`my-branch`.

## Test tool names and descriptions

Groundhog's own agent loop has four actions: list, read, write, run the tests.
A toolset changes only how they are presented (names, descriptions, parameter
names, decoy tools), and every call is mapped back to the same action, so the
two sides differ in wording alone:

```bash
groundhog ab ~/src/myrepo --model ollama:qwen2.5-coder:7b \
    --before-toolset default --after-toolset opaque --repeats 3
```

Presets are `default`, `opaque`, `opaque-bare` (no descriptions),
`claude-code-style` and `anthropic-editor-style`
([what each one varies](groundhog/data/toolsets/README.md)); any JSON file
works too. `run --toolset` and `bench --toolset` take the same values. Every
attempt records the toolset's name and hash, calls to tools that don't exist
are logged with their exact names and arguments, and `compare` refuses to pool
one side's attempts across toolsets.

## In CI

```yaml
- uses: scalingthoughts/groundhog@v1
  with:
    tasks: tasks/pinned.jsonl
    baseline: results/baseline.jsonl
    agent: claude-code
  env:
    ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}
```

Runs when your agent config changes, writes the table to the job summary,
fails on a significant regression. [docs/ci.md](docs/ci.md) covers pinning a
task set, why the test is paired, and how to keep the cost sane.

To check a pull request that edits CLAUDE.md, AGENTS.md or `.claude/`, run
`ab` with the base branch's files against the branch's:
[`examples/ci/ab-on-agent-config.yml`](examples/ci/ab-on-agent-config.yml).
`ab --json` writes a summary for the job to read, and the exit code says which
case you're in: 0 no regression, 1 a significant regression (with
`--fail-on-regression`), 2 it couldn't run.

## Why the scoring is strict

Here is a real attempt from [the study](study/REPORT.md): the task was "add
`count_words()`", the agent was qwen2.5-coder:7b, and the target test passed.

```diff
--- a/toolbox/text.py
+++ b/toolbox/text.py
@@ -1,62 +1,2 @@
-"""Small text helpers."""
-
-def clamp(value, low, high): ...
-def chunk(items, size): ...
-def dedupe(items): ...
-def truncate(value, length, suffix="..."): ...
-def parse_bool(value): ...
-def strip_prefix(value, prefix): ...
-def flatten(nested): ...
-def slugify(value): ...
-def safe_divide(numerator, denominator, default=0.0): ...
+def count_words(text):
+    return len(text.split())
```

One tool call, no read first. `count_words` is correct. Nine other functions
are gone. A harness that checks only the target test calls this a solve.
Across 174 attempts by five local models, that is what it looks like per model:

```
MODEL                       F2P-ONLY    TRUE  OVERSTATED  COLLATERAL
openai:qwen3:8b                17/38   17/38           0           0
openai:qwen2.5-coder:14b        9/22    8/22       +5pts   1 broke 1
openai:qwen2.5-coder:7b         6/38    3/38       +8pts  3 broke 14
openai:llama3.1:latest          2/38    1/38       +3pts   1 broke 1
```

Every patch behind those numbers is in [`study/patches/`](study/patches/),
and `groundhog show 87eb7a4e9b0c` prints the one above. A regression check
that counted these as wins could tell you a worse agent is fine.

## Agents, models and languages

`--agent` runs the coding agent you actually use, in a throwaway checkout,
and grades what it left behind:

| preset | verified | preset | verified |
|---|---|---|---|
| `claude-code` | yes | `gemini` | flags only |
| `opencode` | yes | `cursor` | flags only |
| `aider` | flags only | `copilot` | flags only |
| `codex` | flags only | `goose`, `amp` | flags only |

"Flags only" means the agent's documented non-interactive flags, not a run we
have watched succeed. `groundhog run --list-agents` prints the exact commands;
`--agent-cmd` takes anything else. If you verify a preset, please flip the flag.

An agent with a shell could simply read the fix: the full history is on disk
in the clone Groundhog was given and in its cache. So external agents run
under the OS sandbox (`sandbox-exec` on macOS, `bwrap` on Linux) with the
clone, the cache, the task file and earlier patches unreadable, and a test
checks that an agent which only tries to steal the answer scores 0. Each
attempt records whether it was sandboxed, and the report flags any that were
not. `groundhog doctor` shows whether this
machine has one, a run without one prints a warning before it starts, and
`--sandbox required` refuses to run at all; `--sandbox-deny PATH` covers
another copy of the repo. The public repository on the network is
out of its reach, so a public repo's recent commits remain findable online.

The agent gets the task's tests as a commit on top of the parent, the way
they would look after a teammate pushed failing tests. Before 0.3 they were
uncommitted changes, and the case study found an agent reverting them as if
they were stray edits; with them committed it never did ([#59](../../issues/59)).
`--uncommitted-tests` restores the old behaviour for reproducing earlier
results, and `compare` warns when two runs delivered the tests differently.

`--models` runs Groundhog's own small tool-calling loop against any model:

```
anthropic:claude-sonnet-5     ollama:qwen3:8b        openrouter:anthropic/claude-sonnet-5
openai:gpt-5.2                vllm:my-model          groq:llama-3.3-70b-versatile
deepseek:deepseek-chat        gemini:gemini-2.5-pro  together: xai: mistral: fireworks: cerebras:
```

Local hosts need no key and cost $0. Hosted ones read the usual environment
variable and say where to get one if it is missing. `groundhog run --list-providers`.

### Languages

| language | detected by | runner | status |
|---|---|---|---|
| Python | `pyproject.toml`, `setup.py`, `requirements*.txt` | pytest | validated on five real repos |
| Go | `go.mod` | `go test -json` | validated |
| JavaScript, TypeScript | `package.json` | vitest, jest | validated |
| Rust | `Cargo.toml` | `cargo test` | parser tested; [needs a real crate](../../issues/31) |

No Docker. Environments are inferred from the project's own dependency
declarations and cached. Anything else: `--test-cmd` and `--env-cmd`.

## How a task is built

Take a commit that touched both source and tests. Check out its parent. Copy
in the new tests but none of the new source. Run the tests twice:

```
parent + new tests             must FAIL    (the task is solvable)
parent + new tests + real fix  must PASS    (the task is fair)
```

A candidate becomes a task only if both hold. That single check separates a
bug fix from a refactor, and no amount of diff analysis can. Optionally the
fixed state is run again to reject flaky tests (`--stability`). Tasks that
test the same change (a revert cycle, a re-apply) are collapsed, so a
confidence interval's independence assumption holds.

The agent then sees the repo at the parent commit and the failing test
output. Test files are read-only. Scoring is
FAIL_TO_PASS and PASS_TO_PASS, the same shape SWE-bench uses, and
`groundhog export` writes SWE-bench instances.

### Skip the mining: task packs

Validation runs every candidate's tests several times, so mining a repo
takes a while. `validate` writes a record next to its output
(`tasks.manifest.json`: Groundhog version, repo, HEAD, stability runs,
PASS_TO_PASS scope, date, task-set hash). A task pack is a task file plus a
manifest built from that record. Seven ship with Groundhog (`groundhog
packs`). A pack you build yourself, for example from a team's private
repository, goes under `~/.warren/packs/<name>/<version>/` (or
`$WARREN_HOME`): a `tasks.jsonl` beside a `warren.json` manifest, laid out
like the bundled ones in [`groundhog/data/packs/`](groundhog/data/packs/).
Groundhog finds it there too.

`run`, `ab` and `bench` all take `--pack`; `--pack NAME@VERSION` pins a
version, and an installed pack wins over a bundled one of the same version.
Groundhog checks the task file against the pack's hash before running.

## One run is also a leaderboard

Race several agents or models once, with no "before", and `report` ranks
them. Here from the study's own results file:

```
MODEL                       SOLVED   RATE         95% CI      COST   PER SOLVE   MEDIAN
---------------------------------------------------------------------------------------
openai:qwen3:8b              17/38    45%      30% – 60%         -           -     412s
openai:qwen2.5-coder:14b      8/22    36%      20% – 57%         -           -     111s
openai:qwen2.5-coder:7b       3/38     8%       3% – 21%         -           -      45s
openai:llama3.1:latest        1/38     3%       0% – 13%         -           -     111s
openai:mistral:latest         0/38          not measured         —           —     168s

  The top two intervals overlap — this ordering is not a result. Separating them
  would need roughly 538 tasks (you have 38), or use `groundhog compare`
  for a paired test, which needs far fewer.
```

Every rate carries a Wilson interval, because on a task set this size a gap
of ten points usually is not one. The last row is a model whose output the
harness could not read; it gets a refusal, not a 0%. You also get a Markdown
copy for the pull request, a shields.io badge, a standalone HTML page, every
attempt's diff, and a per-task grid; `groundhog show <task>` opens any
attempt.

Public leaderboards are a weak substitute: across 122 SWE-bench submissions,
repos agree on how to *rank* models (Spearman 0.86), but the median model
swings 36 points between its best and worst repository. "75% on SWE-bench"
says little about your repo. [docs/prior-art.md](docs/prior-art.md) has the
analysis and where Groundhog sits next to SWE-smith, SWE-bench-Live and
SWE-Factory.

## Groundhog on Groundhog

The first real run through `bench` was on this repository's own history: the
last two weeks of commits, 25 candidates, 22 validated tasks, Claude Code on
the newest ten. One command, no configuration:

```bash
groundhog bench . --agent claude-code --limit 10 --since "2 weeks ago"
```

| Model | Solved | Pass rate | 95% CI | F2P-only | Collateral | Median |
|---|---:|---:|---|---:|---|---:|
| claude-code | 10/10 | 100% | 72% – 100% | 10/10 | 0 | 222s |
| ollama:qwen3:8b | 1/10 | 10% | 2% – 40% | 1/10 | 0 | 676s |

The tasks were whole features written from their tests: the `bench` command
itself (eleven minutes), `--jobs` parallelism, `doctor`, the Markdown and
badge outputs, Rust detection. Every patch is in
[`study/dogfood/patches/`](study/dogfood/patches/) beside the human's fix, and
the task set, results and report are alongside. Read the interval, not the
point: ten tasks cannot distinguish 100% from 75%. And this is the easiest
possible target, a small stdlib codebase whose tests specify each feature
completely, so treat it as a demonstration of the pipeline rather than a
capability claim. Each Claude Code patch was also re-applied at its parent
commit with the whole suite run over it, which is the check file-scope
PASS_TO_PASS cannot make: all ten clean. The second row is an 8B local
model on the same tasks through Groundhog's own tool loop, at $0 and about
eleven minutes per attempt on a loaded laptop; it solved the one task whose
test names every string the output must contain. Details in
[`study/dogfood/`](study/dogfood/).

## What the study found

Every study behind Groundhog, including the null results and the failures,
is summarised in [docs/findings.md](docs/findings.md). The first one,
[`study/REPORT.md`](study/REPORT.md), is a pre-registered study of 174
attempts by five local models on five repositories in three languages, on one
laptop, for $0. It reports two things that worked and two that did not:

- **FAIL_TO_PASS-only scoring overstates.** The table above. Every patch is
  saved.
- **Models differ in how they work, not just how often they succeed.** Tool
  call counts, error rates and time-to-first-edit separate models that all
  scored zero.
- **The validity gate failed, twice.** A cripple test (same model, one turn
  instead of fourteen) did not score worse, because the un-crippled score was
  8% and there was no headroom. Reported as a failure, not buried.
- **One model was unmeasurable.** mistral wrote plausible fixes as markdown
  fences instead of tool calls. Groundhog refuses to print a percentage for a
  run like that rather than publishing a clean-looking 0%.

## What it cannot tell you

A solve rate is the share of *this slice* an agent can close: single commits
that changed source and tests, 3 to 200 lines, at most five files, with tests
that fail without the fix. That excludes features, refactors, multi-commit
work and every bug fixed without a regression test. Read it as a comparable
index across agent configurations, not as a forecast of your backlog.

That slice is mostly easy. Every task gets a difficulty tier (easy, medium,
hard) from a points score anyone can check by hand: files touched, lines
changed, test lines added, and whether it touches concurrency.
`report`, `compare` and `ab` break results down by tier. The case study's 36
tasks were 25 easy, 8 medium and 3 hard, and Sonnet 5 solved all of them, so
it could show a drop but never an improvement. `--min-difficulty medium` or
`hard` on `mine`, `bench` or `ab` keeps only harder tasks and lifts the size
caps to 800 lines and fifteen files ([#62](../../issues/62)).

Public repos may be in training data; a private repo is the cleanest
evaluation distribution there is. Tests are a proxy for correctness, and an
agent can pass them in ways a reviewer would reject. Building an environment
runs the repository's own install and test suite on your machine, so do not
point this at code you do not trust. The full list, including the bugs that
bit us, is in [docs/limitations.md](docs/limitations.md).

## Documentation

[docs/](docs/README.md) has the rest: [how it works](docs/how-it-works.md),
the [command reference](docs/commands.md), [findings](docs/findings.md),
[the statistics](docs/ab-statistics.md), [CI](docs/ci.md), and
[a checklist for coding agents running Groundhog](docs/using-with-agents.md).

## Contributing

About 8,000 lines of stdlib Python in stages that each do one thing.
[CONTRIBUTING.md](CONTRIBUTING.md) explains how they fit, and
[AGENTS.md](AGENTS.md) is the guide for AI coding agents working here. Most wanted:
[verify an agent preset](../../issues/39),
[harder tasks](../../issues/62),
[validate a Rust crate](../../issues/31).

- [Good first issues](../../issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
- [Help wanted](../../issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22)
- [What people use this for](docs/use-cases.md) · [Research use](docs/research.md) · [CI](docs/ci.md)

## Citing

GitHub's "Cite this repository" button reads [`CITATION.cff`](CITATION.cff).
Please also report `groundhog --version`, the repository, the commit range
mined, and the task-set hash that `validate` prints. Task sets differ between
repositories and time windows, so a number without them is not reproducible.

```bibtex
@software{sv_groundhog_2026,
  author  = {Shankaranarayanan Venkataraman, Abhinav},
  title   = {{Groundhog}: Replaying Git History as a Regression Test for Coding Agents},
  year    = {2026},
  version = {0.3.0},
  url     = {https://github.com/scalingthoughts/groundhog},
  license = {Apache-2.0}
}
```

## License

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Diffs and excerpts from the seven projects used as test subjects keep their own MIT and BSD licenses; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
