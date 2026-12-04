# Command reference

Generated from each command's `--help` by `scripts/gen_command_docs.py`;
don't edit by hand. For what to run when, start with the
[README](../README.md); for how the commands fit together, see
[how-it-works.md](how-it-works.md).

`groundhog --help` lists the commands, and `groundhog --version` prints the
version to report with any result.

| command | what it does |
|---|---|
| [`bench`](#groundhog-bench) | mine, validate, run and report in one go (start here) |
| [`ab`](#groundhog-ab) | check one change to your agent: same tasks, before and after |
| [`mine`](#groundhog-mine) | find commits that changed source and tests together |
| [`validate`](#groundhog-validate) | keep only the ones that fail without the fix |
| [`run`](#groundhog-run) | run agents against the validated tasks |
| [`report`](#groundhog-report) | print the table; --markdown / --json / --site for other forms |
| [`badge`](#groundhog-badge) | write a shields.io badge JSON from a results file |
| [`show`](#groundhog-show) | one task: its tests, every attempt, every patch |
| [`packs`](#groundhog-packs) | list the ready-made task packs (use one with --pack) |
| [`doctor`](#groundhog-doctor) | check git, python, uv, ollama, keys and agent binaries |
| [`compare`](#groundhog-compare) | paired comparison of two runs, for CI and ablations |
| [`export`](#groundhog-export) | write validated tasks in SWE-bench instance format |
| [`demo`](#groundhog-demo) | see all of the above run end to end, no API key needed |

## groundhog bench

```
usage: groundhog bench [-h] [--models MODELS] [--agent AGENT] [--agent-cmd AGENT_CMD]
                       [--sandbox {auto,required,off}] [--since SINCE]
                       [--min-difficulty {easy,medium,hard}] [--limit LIMIT] [--repeats REPEATS]
                       [--jobs JOBS] [--p2p-scope {file,full}] [--stability STABILITY]
                       [--timeout TIMEOUT] [--max-spend MAX_SPEND] [--env-cmd ENV_CMD]
                       [--test-cmd TEST_CMD] [--venv VENV] [--no-auto-env] [--out-dir OUT_DIR]
                       [--fresh] [--sandbox-deny PATH] [--agent-timeout AGENT_TIMEOUT]
                       [--sample N] [--seed SEED] [--system-prompt FILE] [--toolset NAME|FILE]
                       [--no-patches] [--uncommitted-tests] [--pack NAME[@VERSION]] [--no-color]
                       [repo]

One command from a repository to a table.

    groundhog bench pallets/click --agent claude-code
    groundhog bench ~/src/myrepo --models ollama:qwen3:8b --limit 10

mine -> validate -> run -> report, with the paths threaded for you, under
.groundhog/<repo>/. The second run finds the task set already there and
skips straight to the race, resuming any attempts that were interrupted.
Pass --fresh to mine again.

Each step is printed as the command it runs, so this doubles as a worked
example of the four-command form once you want to change something.

positional arguments:
  repo                  path or URL (optional with --pack)

options:
  -h, --help            show this help message and exit
  --models MODELS       comma separated provider:model list
  --agent AGENT         a preset external agent (see `groundhog run --list-agents`)
  --agent-cmd AGENT_CMD
                        any external agent command
  --sandbox {auto,required,off}
                        keep external agents away from the clone and cache (see run --help)
  --since SINCE         how far back to mine
  --min-difficulty {easy,medium,hard}
                        keep only tasks at least this hard (raises the mining size caps)
  --limit LIMIT         tasks to run (0 for all)
  --repeats REPEATS
  --jobs JOBS
  --p2p-scope {file,full}
  --stability STABILITY
                        re-run the fixed state N times to catch flaky tests (default 2)
  --timeout TIMEOUT
  --max-spend MAX_SPEND
  --env-cmd ENV_CMD
  --test-cmd TEST_CMD
  --venv VENV           use this environment instead of building one
  --no-auto-env         do not detect or build an environment (with --test-cmd)
  --out-dir OUT_DIR     default .groundhog/<repo name>/
  --fresh               mine and validate again, discard results
  --sandbox-deny PATH   another path the agent must not read, e.g. a second clone; repeatable
  --agent-timeout AGENT_TIMEOUT
                        seconds an external agent may run per task
  --sample N            a reproducible random subset of N tasks (see --seed)
  --seed SEED           seed for --sample
  --system-prompt FILE  replace the built-in loop's system prompt
  --toolset NAME|FILE   how the built-in loop's tools are presented (see run --toolset)
  --no-patches          do not save each attempt's diff
  --uncommitted-tests   leave the task's tests uncommitted, as before 0.3 (#59)
  --pack NAME[@VERSION]
                        use a task pack (see `groundhog packs`); the repo defaults to its source
  --no-color
```

## groundhog ab

```
usage: groundhog ab [-h] [--agent AGENT | --agent-cmd AGENT_CMD | --model PROVIDER:MODEL]
                    [--before BEFORE] [--after AFTER] [--before-cmd BEFORE_CMD]
                    [--after-cmd AFTER_CMD] [--labels LABELS] [--files PATHS]
                    [--before-files REF|DIR] [--after-files REF|DIR] [--files-from REPO]
                    [--files-policy {replace,merge}] [--toolset NAME|FILE]
                    [--before-toolset NAME|FILE] [--after-toolset NAME|FILE] [--limit LIMIT]
                    [--sample N] [--seed SEED] [--repeats REPEATS] [--plan]
                    [--pilot-tasks PILOT_TASKS] [--pilot-repeats PILOT_REPEATS]
                    [--min-effect POINTS] [--since SINCE] [--stability STABILITY]
                    [--min-difficulty {easy,medium,hard}] [--timeout TIMEOUT]
                    [--agent-timeout AGENT_TIMEOUT] [--sandbox {auto,required,off}]
                    [--sandbox-deny PATH] [--commit-tests | --uncommitted-tests] [--tasks TASKS]
                    [--pack NAME[@VERSION]] [--out-dir OUT_DIR] [--fresh] [--fail-on-regression]
                    [--json PATH] [--no-color]
                    [repo]

Check one change to your coding agent, in one command.

    groundhog ab ~/src/myrepo --agent claude-code \
        --before "--model claude-sonnet-5" --after "--model claude-haiku-4-5"

Runs the same real tasks from your history with the agent as it is and as
you are about to change it, then says what got better, what got worse and
what broke. The tasks come from .groundhog/<repo>/tasks.jsonl if `bench`
already made them; otherwise they are mined and validated first.

The two setups take turns task by task, alternating which goes first, so
neither gets a quieter machine or a later hour. Run it again to resume.

positional arguments:
  repo                  path or URL (optional with --pack)

options:
  -h, --help            show this help message and exit
  --agent AGENT         a preset external agent, e.g. claude-code
  --agent-cmd AGENT_CMD
                        any agent command; --before/--after are appended to it
  --model PROVIDER:MODEL
                        Groundhog's built-in loop with this model, instead of an external agent;
                        the sides differ by --before-toolset/--after-toolset
  --before BEFORE       flags added to the agent command for the current setup
  --after AFTER         flags added to the agent command for the changed setup
  --before-cmd BEFORE_CMD
                        the whole command for the current setup, instead of --before
  --after-cmd AFTER_CMD
                        the whole command for the changed setup, instead of --after
  --labels LABELS       names for the two setups, e.g. sonnet,haiku
  --limit LIMIT         use only the first N tasks (0 for all); not random, see --sample
  --sample N            a reproducible random subset of N tasks (see --seed)
  --seed SEED           seed for --sample and the --plan pilot
  --repeats REPEATS     attempts per task per setup
  --plan                run a small pilot, then say how many tasks and repeats the real run needs
  --pilot-tasks PILOT_TASKS
                        tasks in the --plan pilot
  --pilot-repeats PILOT_REPEATS
                        attempts per task per setup in the pilot
  --min-effect POINTS   for --plan: the smallest change in solve rate, in points, worth detecting
  --since SINCE         how far back to mine, if there are no tasks yet
  --stability STABILITY
  --min-difficulty {easy,medium,hard}
                        when building tasks, keep only ones at least this hard
  --timeout TIMEOUT     seconds for each test run
  --agent-timeout AGENT_TIMEOUT
                        seconds the agent may run per task
  --sandbox {auto,required,off}
  --sandbox-deny PATH
  --commit-tests        give the agent the task's tests as a commit (the default, #59)
  --uncommitted-tests   leave the tests uncommitted, as before 0.3
  --tasks TASKS         default .groundhog/<repo>/tasks.jsonl
  --pack NAME[@VERSION]
                        use a task pack (see `groundhog packs`); the repo defaults to its source
  --out-dir OUT_DIR     default .groundhog/<repo>/ab/<task set>/<before>-vs-<after>/
  --fresh               discard earlier results for these labels and task set, instead of resuming
  --fail-on-regression  exit 1 if the changed setup is clearly worse (for CI); 2 always means it
                        couldn't run
  --json PATH           write a machine-readable summary of the run (schema groundhog.ab/1)
  --no-color

instruction and config files (#79):
  --files PATHS         comma-separated paths under test, e.g. CLAUDE.md,.claude or AGENTS.md
  --before-files REF|DIR
                        where the current setup's files come from
  --after-files REF|DIR
                        where the changed setup's files come from
  --files-from REPO     the git repository holding those refs (default: the repo under test)
  --files-policy {replace,merge}
                        replace (default): remove each task's own copies of the paths first, so
                        the sides differ only in the files under test; merge: keep files a side
                        doesn't provide

built-in loop toolsets (#84):
  --toolset NAME|FILE   the toolset both sides use (default: default)
  --before-toolset NAME|FILE
                        the current setup's toolset
  --after-toolset NAME|FILE
                        the changed setup's toolset
```

## groundhog mine

```
usage: groundhog mine [-h] [--since SINCE] [--limit LIMIT] [--max-source-lines MAX_SOURCE_LINES]
                      [--min-source-lines MIN_SOURCE_LINES] [--max-source-files MAX_SOURCE_FILES]
                      [--min-difficulty {easy,medium,hard}] [--out OUT] [--verbose]
                      repo

Mine benchmark task candidates from a repository's git history.

A candidate is a commit that changes both source and tests. We keep the tests
and throw away the source change; the model's job is to write source that makes
the tests pass again. Because the tasks come from commits, a repo's recent
history is a benchmark no model has been trained on.

This stage is pure git analysis -- fast, no test execution. Validating that a
candidate actually fails-then-passes happens in validate.py.

positional arguments:
  repo                  path to a git repository, or a URL such as pallets/click

options:
  -h, --help            show this help message and exit
  --since SINCE         only consider commits after this date
  --limit LIMIT         how many commits to scan
  --max-source-lines MAX_SOURCE_LINES
                        default 200; 800 with --min-difficulty medium or hard
  --min-source-lines MIN_SOURCE_LINES
  --max-source-files MAX_SOURCE_FILES
                        default 5; 15 with --min-difficulty medium or hard
  --min-difficulty {easy,medium,hard}
                        keep only tasks at least this hard (see difficulty() for the score)
  --out OUT
  --verbose             show why commits were rejected
```

## groundhog validate

```
usage: groundhog validate [-h] [--candidates CANDIDATES] [--out OUT] [--test-cmd TEST_CMD]
                          [--venv VENV] [--no-auto-env] [--timeout TIMEOUT] [--env-cmd ENV_CMD]
                          [--p2p-scope {file,full}] [--limit LIMIT] [--keep-duplicates]
                          [--stability N]
                          repo

Validate mined candidates by actually running the tests.

A candidate is only a real task if the tests fail without the source change and
pass with it. That single check is what separates a genuine bug fix from a
refactor or a formatting commit -- no amount of diff analysis can tell them
apart, but two test runs can.

For each candidate we build a worktree at the parent commit, copy in the new
tests, and run them twice:

    parent + new tests              -> must FAIL   (the task is solvable)
    parent + new tests + real fix   -> must PASS   (the task is fair)

positional arguments:
  repo                  path or URL

options:
  -h, --help            show this help message and exit
  --candidates CANDIDATES
  --out OUT
  --test-cmd TEST_CMD
  --venv VENV           virtualenv to run tests inside (auto-built if omitted)
  --no-auto-env         do not build an environment automatically
  --timeout TIMEOUT
  --env-cmd ENV_CMD     wrap every test command, e.g. "conda run -n myenv {cmd}"
  --p2p-scope {file,full}
                        which tests must stay green: the task's own files, or the whole suite.
                        Defaults to file for Python, full for Go.
  --limit LIMIT         stop after N candidates
  --keep-duplicates     keep tasks defined by the same tests flipping
  --stability N         run the fixed state N times and reject tasks whose tests flip (default 1)
```

## groundhog run

```
usage: groundhog run [-h] [--models MODELS] [--list-providers] [--tasks TASKS]
                     [--pack NAME[@VERSION]] [--out OUT] [--venv VENV] [--no-auto-env]
                     [--test-cmd TEST_CMD] [--timeout TIMEOUT] [--max-turns MAX_TURNS]
                     [--max-nudges MAX_NUDGES] [--agent AGENT | --agent-cmd AGENT_CMD]
                     [--list-agents] [--agent-timeout AGENT_TIMEOUT]
                     [--sandbox {auto,required,off}] [--sandbox-deny PATH]
                     [--commit-tests | --uncommitted-tests] [--overlay DIR] [--no-patches]
                     [--resume] [--max-spend MAX_SPEND] [--limit LIMIT] [--repeats REPEATS]
                     [--jobs N] [--sample N] [--seed SEED] [--system-prompt FILE]
                     [--toolset NAME|FILE]
                     [repo]

Race models against validated tasks.

Each model gets the repo at the parent commit with the new tests already in
place, plus the failing test output. It may read and write source files but not
the tests. When it stops, we run the tests once more and that is the score --
no partial credit, no judge model, no rubric.

positional arguments:
  repo                  path or URL (optional with --pack)

options:
  -h, --help            show this help message and exit
  --models MODELS       comma separated, e.g. anthropic:claude-opus-5,ollama:qwen3:8b (see --list-
                        providers)
  --list-providers      print every provider prefix with its endpoint and key variable
  --tasks TASKS
  --pack NAME[@VERSION]
                        use a task pack (see `groundhog packs`); the repo defaults to its source
  --out OUT
  --venv VENV           virtualenv to run tests inside (auto-built if omitted)
  --no-auto-env
  --test-cmd TEST_CMD
  --timeout TIMEOUT
  --max-turns MAX_TURNS
  --max-nudges MAX_NUDGES
                        times to push back on a premature finish
  --agent AGENT         run a known coding agent by name: claude-code, aider, codex, opencode,
                        gemini, cursor, copilot, goose, amp (see --list-agents)
  --agent-cmd AGENT_CMD
                        run any external agent instead of the built-in loop. Placeholders:
                        {prompt_file} {prompt} {repo} {test_cmd}. e.g. --agent-cmd "aider --yes
                        --message-file {prompt_file}"
  --list-agents         print the preset table and exit
  --agent-timeout AGENT_TIMEOUT
                        seconds an external agent may run
  --sandbox {auto,required,off}
                        run external agents where the source clone, cache, task file and patches
                        are unreadable: auto (if available), required, off
  --sandbox-deny PATH   another path the agent must not read, e.g. a second clone; repeatable
  --commit-tests        give the agent the task's tests as a commit on top of the parent (the
                        default since 0.3, #59)
  --uncommitted-tests   leave the task's tests as uncommitted changes, as before 0.3; use it to
                        reproduce earlier results
  --overlay DIR         lay these instruction/config files over each workspace (written by ab
                        --files)
  --no-patches          do not save each attempt's diff
  --resume              append to --out, skipping attempts already recorded there
  --max-spend MAX_SPEND
                        stop cleanly once cumulative cost would exceed this (USD)
  --limit LIMIT
  --repeats REPEATS     attempts per task; >1 is required for any claim about a small effect
  --jobs N              attempts to run concurrently; each has its own worktree
  --sample N            a reproducible random subset of N tasks (see --seed)
  --seed SEED           seed for --sample; same seed, same tasks
  --system-prompt FILE  replace the built-in loop's system prompt; its hash is recorded per
                        attempt
  --toolset NAME|FILE   how the built-in loop's tools are named and described: a preset (default,
                        opaque, opaque-bare, claude-code-style, anthropic-editor-style) or a
                        JSON/TOML file; recorded per attempt (#84)
```

## groundhog compare

```
usage: groundhog compare [-h] [--model MODEL] [--label-a LABEL_A] [--label-b LABEL_B]
                         [--fail-under FAIL_UNDER] [--fail-on-regression] [--json JSON]
                         [--tasks TASKS] [--min-effect POINTS] [--only-tasks FILE] [--no-color]
                         baseline current

Compare two Groundhog runs on the same task set.

This is the regression check: run before a change, run after, compare. It is
also how you run an ablation -- change one thing about the agent, hold the tasks
fixed, and see whether the difference survives a significance test.

Exits non-zero when a run has regressed, so it can gate CI.

positional arguments:
  baseline              results from before the change
  current               results from after the change

options:
  -h, --help            show this help message and exit
  --model MODEL         restrict both sides to one model
  --label-a LABEL_A
  --label-b LABEL_B
  --fail-under FAIL_UNDER
                        exit 1 if the current pass rate falls below this (0-1)
  --fail-on-regression  exit 1 if the current run is significantly worse
  --json JSON
  --tasks TASKS         task file, for the difficulty breakdown on older results
  --min-effect POINTS   the smallest quality drop that matters to you; a cheaper side is called
                        'at most this much worse' only if the interval rules out a larger drop
  --only-tasks FILE     compare only the tasks in this task file, ignoring other records
  --no-color            plain text; also honours NO_COLOR
```

## groundhog report

```
usage: groundhog report [-h] [--results RESULTS] [--repo REPO] [--site SITE] [--template TEMPLATE]
                        [--tasks TASKS] [--cutoff NAME=YYYY-MM-DD] [--markdown FILE] [--json FILE]
                        [--title TITLE] [--no-color]

Turn a results file into a terminal table and a standalone leaderboard page.

options:
  -h, --help            show this help message and exit
  --results RESULTS
  --repo REPO           repo name shown on the page
  --site SITE           also write a standalone HTML page here
  --template TEMPLATE   HTML template for --site (default: the one shipped with Groundhog)
  --tasks TASKS         validated tasks, for the change-shape breakdown
  --cutoff NAME=YYYY-MM-DD
                        training cutoff for a model, for the contamination split
  --markdown FILE       also write the report as GitHub Markdown (- for stdout)
  --json FILE           also write the summarised rows as JSON (- for stdout)
  --title TITLE         heading for the Markdown report
  --no-color            plain text; also honours NO_COLOR
```

## groundhog show

```
usage: groundhog show [-h] [--model MODEL] [--tasks TASKS] [--results RESULTS] [--patches PATCHES]
                      [--no-diff] [--color {auto,always,never}]
                      task

Inspect one task: what it asked, and what every agent did to it.

    groundhog show 87eb7a4e9b0c
    groundhog show 87eb7a4e9b0c --model qwen2.5-coder:7b

After a run the interesting question is *how* an attempt failed, and the
answer is spread over tasks/*.jsonl, results/*.jsonl and results/patches/.
This assembles it. The human's patch is printed last, for comparison.

positional arguments:
  task                  task id (sha prefix)

options:
  -h, --help            show this help message and exit
  --model MODEL         only this model's attempts (provider prefix optional)
  --tasks TASKS         task files to search (default: tasks/*.jsonl)
  --results RESULTS     result files to search (default: results/*.jsonl)
  --patches PATCHES     patch directories (default: results/patches, study/patches)
  --no-diff             omit the patches
  --color {auto,always,never}
```

## groundhog packs

```
usage: groundhog packs [-h]

groundhog packs: list the task packs this machine can run.

options:
  -h, --help  show this help message and exit
```

## groundhog export

```
usage: groundhog export [-h] --tasks TASKS [--out OUT] [--repo-name REPO_NAME] [--jsonl] repo

Export validated tasks in SWE-bench's instance format.

Groundhog's output is the same shape SWE-bench consumes, so exporting makes
these tasks usable by SWE-agent, existing evaluation harnesses and training
pipelines instead of being a dead end. This plugs into that ecosystem rather
than competing with it.

One honest difference to know before mixing the two. SWE-bench's
`problem_statement` is a human-written GitHub issue -- vague, and part of what
it tests is understanding it. Groundhog has no issue text; a task is defined by
its failing tests. The exported `problem_statement` says so explicitly rather
than dressing a commit subject up as a bug report, because an agent given an
exact executable spec is doing a different job from one given a complaint.

positional arguments:
  repo                  the repository the tasks were mined from (path or URL)

options:
  -h, --help            show this help message and exit
  --tasks TASKS         validated tasks
  --out OUT
  --repo-name REPO_NAME
                        owner/name as SWE-bench records it (default: directory name)
  --jsonl               write JSON Lines instead of a JSON array
```

## groundhog badge

```
usage: groundhog badge [-h] [--results RESULTS] [--out OUT] [--model MODEL] [--label LABEL]

A shields.io endpoint badge for a results file.

    groundhog badge --results results/results.jsonl --out badge.json

Commit badge.json (or publish it on Pages) and put this in the README:

    ![agent pass rate](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/OWNER/REPO/main/badge.json)

The badge refuses to show a number for a model the harness could not read,
for the same reason the report does: a percentage in a README is the most
context-free place a number can live, and a wrong one lives there forever.

options:
  -h, --help         show this help message and exit
  --results RESULTS
  --out OUT
  --model MODEL      one model's rate; default is the best measured model
  --label LABEL
```

## groundhog doctor

```
usage: groundhog doctor [-h] [--no-color]

Check the machine before a run, so the first error is not four worktrees deep.

    $ groundhog doctor

Every first-run failure is environmental: no git, Python too old, uv missing
so installs crawl, Ollama not running, the agent binary not on PATH, a key
unset. Each surfaces as a different error at a different depth. This lists
them in one place. Only git and Python are fatal; the rest is information.

options:
  -h, --help  show this help message and exit
  --no-color
```

## groundhog demo

```
usage: groundhog demo [-h] [--keep KEEP] [--limit LIMIT]

A self-contained demonstration: `python -m groundhog demo`.

Builds a small repository with real git history, mines tasks from it, validates
them, and runs four scripted agents against them. No API key, no network, about
a minute.

The agents are deliberate: one fixes the bug, one fixes it *and* breaks another
module, one fixes it *and* edits the test, one does nothing. Only the first
should score. That is the whole claim this project makes, and it is checkable
here without trusting a README.

Every command is printed before it runs, so the demo doubles as a tutorial for
the CLI.

options:
  -h, --help     show this help message and exit
  --keep KEEP    build the demo repo here and leave it behind
  --limit LIMIT  tasks to run each agent against
```
