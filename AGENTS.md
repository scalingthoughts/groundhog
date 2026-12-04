# Notes for coding agents working on Groundhog

This file is for an AI coding agent (Claude Code, Codex, Cursor, and so on)
changing Groundhog's own code. To run Groundhog on someone's repository
instead, read [docs/using-with-agents.md](docs/using-with-agents.md).

## What this project is

Groundhog turns a repository's git history into tasks for coding agents and
grades the agents strictly. It's a measurement tool, so a change that makes a
number look better without making it more true is a bug. Read
[docs/how-it-works.md](docs/how-it-works.md) before changing a stage.

## Rules that are not up for negotiation

1. **Don't weaken the task check.** A task is real only if its tests fail at
   the parent commit and pass with the real fix. Don't loosen it, skip it or
   cache around it.
2. **Don't weaken grading.** Solved means the target tests pass, no
   previously passing test broke, and no test file changed. Don't add
   partial credit, judge models or rubrics.
3. **Never report a number without saying how it was produced.** If Groundhog
   can't measure something (cost the agent didn't report, a model whose tool
   calls it can't parse, a run without a sandbox), it says "unknown" or
   refuses. It never prints 0.
4. **Standard library only.** No runtime dependencies, and Python 3.10
   compatible (CI runs 3.10 and 3.12). `tomllib` is the one 3.11 module, and
   it's guarded.
5. **Old results must still load.** Results files are JSONL records that
   people keep. A new field needs a default for records that lack it.
   `compare` must keep reading files written by earlier versions.

## Working in the repository

```bash
uv run --with pytest python -m pytest -q          # full suite, about 3 minutes
uv run --with pytest python -m pytest -q tests/test_compare.py   # one file
python -m groundhog demo                           # end-to-end, 15 seconds, no key
python scripts/check_links.py                      # documentation links (also a test)
```

The tests build throwaway git repositories, so nothing is downloaded or
mocked. The sandbox tests need `sandbox-exec` (macOS) or `bwrap` (Linux) and
skip without one, unless `GROUNDHOG_REQUIRE_SANDBOX=1` is set, as it is in CI.

After changing any command's flags or help text, regenerate the reference:

```bash
python scripts/gen_command_docs.py                 # writes docs/commands.md
```

| when you change | also check |
|---|---|
| a flag or help text | `docs/commands.md` (regenerate), the README section that shows it |
| `compare`, `ab` or `stats` output | the outputs quoted in README.md, `docs/ab-statistics.md` |
| the demo | `examples/demo-output.txt` (re-capture without colour codes or temp paths) |
| a toolset preset | `groundhog/data/toolsets/README.md`, and the default's prompt hash must stay `ffaf336128f3` |
| a task pack | its `warren.json` sha256; packs are checked against it on every use |

## The `study/` folder is a record, not code

`study/`, `analysis/` and `results/` hold experiments as they were run:
pre-registrations, raw attempt records, patches, logs and write-ups.

- Don't edit a pre-registration after its run started. Append a dated
  deviation note instead.
- Don't edit raw records (`*.jsonl`, `patches/`, `logs/`).
- When a write-up turns out wrong, add a dated correction beside the original
  text. Don't silently rewrite it.
- New experiments follow the same order: pre-register and commit, run from a
  pinned commit (a git worktree, so other work can't change the code under a
  long run), then write up every hypothesis, including nulls and failures.
  Paid model runs need the maintainer's approval first.

## Style

- Output and docs are plain English for someone who isn't a statistician.
  Put the answer first and the statistic after it ("no clear difference: 2
  tasks got worse, which 36 tasks can't tell from luck"), and say what a
  null result can and can't rule out.
- Comments say why, not what.
- Commit messages: a plain summary line with the issue number, then a body
  that explains the reason and any number that changed.
