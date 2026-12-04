# How Groundhog works

Groundhog has four stages. Each reads and writes plain JSONL, so each can run,
be inspected and be tested on its own. `bench` and `ab` run them for you.

```
mine       git history   -> candidates.jsonl   commits that changed source and tests together
validate   candidates    -> tasks.jsonl        only those whose tests fail without the fix and pass with it
run        tasks         -> results.jsonl      one record per attempt, plus its patch
report /   results       -> tables, verdicts   report ranks one run; compare and ab pair two
compare
```

## 1. Mine (`groundhog mine`)

Pure git, no execution. A candidate is a single commit that touched both
source files and test files, within size limits: 3 to 200 changed lines and
at most five files by default. `--min-difficulty medium` or `hard` raises the
limits to 800 lines and fifteen files and keeps only harder candidates.
Merge commits are skipped, and documentation, configuration, lock files and
vendored code don't count as source.

## 2. Validate (`groundhog validate`)

Each candidate becomes a task only if two test runs agree:

```
parent commit + the commit's new tests              must FAIL   (the task is solvable)
parent commit + the commit's new tests + real fix   must PASS   (the task is fair)
```

That one check separates a bug fix or feature from a refactor, which no
amount of diff reading can. The tests that flip from failing to passing
become the task's FAIL_TO_PASS set. Tests that passed before and after become
PASS_TO_PASS: by default those in the task's own test files, or the whole
suite with `--p2p-scope full` (the default for Go). `--stability N` re-runs the fixed state
to drop flaky tests. Tasks that test the same change, such as a revert and a
re-apply, are collapsed into one, so tasks stay independent.

The test environment is inferred from the repository's own declarations:
`pyproject.toml`, `setup.py` or `requirements*.txt` for Python, `go.mod`,
`package.json`, and `Cargo.toml`. It is built once and cached under
`~/.cache/groundhog`. There's no Docker. `--test-cmd` and `--env-cmd`
override the inference.

`validate` writes `tasks.manifest.json` beside the tasks: Groundhog version,
repository, HEAD, stability runs, PASS_TO_PASS scope, date, and the task
set's hash. Quote that hash with any result.

## 3. Run (`groundhog run`)

For each task and each agent or model, Groundhog:

1. Makes a throwaway checkout at the parent commit, with no later history in
   it.
2. Adds the task's tests as a commit on top, the way a teammate's failing
   tests would arrive (`--uncommitted-tests` gives the pre-0.3 behaviour).
3. Starts the agent with the failing test output as its prompt.
4. When the agent stops, runs the tests and grades what it left behind.

There are two kinds of agent:

- **External agents** (`--agent claude-code`, `--agent-cmd '...'`): the coding
  agent you actually use, run headless. On macOS (`sandbox-exec`) and Linux
  (`bwrap`) it runs under the OS sandbox, with the source clone, the clone
  cache, the task file and earlier patches unreadable. Otherwise it could
  read the real fix from disk. `--sandbox required` refuses to run without a
  sandbox. Each attempt records whether it was sandboxed.
- **The built-in loop** (`--models anthropic:...`, `ollama:...`): a small
  tool-calling loop with four actions (list, read, write, run the tests) that
  talks to any provider directly. `--toolset` changes how those tools are
  presented without changing what they do.

Each attempt appends one JSON record to the results file: solved or not,
which tests passed or broke, whether a test file was edited, time, tokens,
cost as the agent reported it, tool-call counts, the sandbox, and the patch
file's path. `groundhog show <task-id>` prints a task with every attempt and
patch.

## 4. Grade

An attempt is **solved** only if all three hold:

- every FAIL_TO_PASS test passes;
- no PASS_TO_PASS test broke;
- no test file was changed.

There's no partial credit, judge model or rubric. Records keep
`fail_to_pass_passed` separately, so you can see what a harness that only
checks the target tests would have reported.

## 5. Report and compare

- `report` ranks one run's agents, each with a Wilson 95% interval, and says
  when two intervals overlap, meaning the order isn't a result.
- `compare A B` pairs two runs over the same tasks. With one attempt per task
  it uses exact McNemar and Newcombe's paired interval. With repeats it uses
  an exact sign-flip test on per-task solve fractions and a bootstrap over
  tasks. It also prints what size of change the run could have detected,
  plus behaviour, cost and time, each marked only when it survives a Holm
  correction. [ab-statistics.md](ab-statistics.md) has the method and the
  checks behind it.
- `ab` mines or reuses a task set, runs both setups on each task in turn,
  alternating which goes first, then runs `compare`. `--plan` runs a small
  pilot first and estimates how many tasks and repeats a run needs.

## Where things go

`bench` and `ab` write under `.groundhog/<repo>/` in the current directory:

```
.groundhog/<repo>/
  candidates.jsonl      from mine
  tasks.jsonl           from validate; pin this to compare runs fairly
  tasks.manifest.json   how the tasks were validated, and their hash
  results.jsonl         one record per attempt
  patches/              every attempt's diff, beside the human fix
  report.md, index.html, badge.json
  ab/<task set>/<before>-vs-<after>/   ab's per-side results, setups.json, logs, compare.txt
```

Test environments and clones of remote repositories are cached under
`~/.cache/groundhog`.

## Source map

| module | stage |
|---|---|
| `mine.py` | candidates from git history |
| `validate.py`, `environment.py` | the fail/pass check; building test environments |
| `run.py`, `agents.py`, `models.py`, `toolsets.py`, `sandbox.py`, `overlay.py` | attempts: external agents, the built-in loop, providers, tool presentation, isolation, `--files` overlays |
| `traces.py`, `behaviour.py`, `costs.py` | reading agents' event streams for tool calls, tokens and cost |
| `report.py`, `compare.py`, `stats.py`, `secondary.py` | tables, paired tests, intervals, power |
| `bench.py`, `ab.py` | the one-command workflows |
| `packs.py`, `repos.py`, `export.py`, `show.py`, `badge.py`, `doctor.py`, `demo.py` | packs, remote repos, SWE-bench export, inspection, setup checks |

Everything is standard-library Python 3.10+, with no runtime dependencies.
