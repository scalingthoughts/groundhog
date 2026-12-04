# Groundhog documentation

New here? The [README](../README.md) has the quick start: install, a demo
that needs no API key, and the commands for comparing two agent setups.

## Using it

| page | read it for |
|---|---|
| [Install](../README.md#install) | installing, and what `groundhog doctor` checks |
| [How it works](how-it-works.md) | the four stages, how grading works, where results go |
| [Command reference](commands.md) | every command and flag, generated from `--help` |
| [Use cases](use-cases.md) | what people use Groundhog for |
| [In CI](ci.md) | a regression check on pull requests that change your agent's setup |
| [Running it from a coding agent](using-with-agents.md) | the checklist for an agent (or a person) running a comparison: size it, get approval, report honestly |
| [Toolsets](../groundhog/data/toolsets/README.md) | presenting the built-in loop's tools under other names |
| [Limitations](limitations.md) | what a result can't tell you, and the bugs that bit us |

## Reading results

| page | read it for |
|---|---|
| [Findings](findings.md) | what every study found, including the failures |
| [How `ab` decides](ab-statistics.md) | the paired test, intervals, power and how they were checked |
| [Research use](research.md) | using Groundhog in an eval study: fresh tasks, export, reporting |
| [Prior art](prior-art.md) | where Groundhog sits next to SWE-bench, SWE-smith and others |

## Contributing

| page | read it for |
|---|---|
| [CONTRIBUTING](../CONTRIBUTING.md) | setup, where to start, what gets a change accepted |
| [AGENTS.md](../AGENTS.md) | rules for AI coding agents changing this repository |
| [SECURITY](../SECURITY.md) | what Groundhog runs on your machine, and reporting a vulnerability |
