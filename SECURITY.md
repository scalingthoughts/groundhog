# Security

## What Groundhog runs on your machine

Groundhog executes code from the repositories you point it at.

- `validate` and `run` install each repository's declared dependencies and
  run its test suite, so a malicious repository can run arbitrary code as
  your user. Only point Groundhog at code you would be willing to run
  yourself, or run it in a VM or container.
- External agents (`--agent`, `--agent-cmd`) run with your user's
  permissions. On macOS (`sandbox-exec`) and Linux (`bwrap`) Groundhog hides
  the answer from them: the source clone, its cache, the task file and
  earlier patches. That is isolation for measurement, not a security
  boundary. The agent can still use the network and your home directory.
  See [docs/limitations.md](docs/limitations.md).
- API keys are read from environment variables and sent only to the
  provider they belong to. Groundhog never writes them to results or logs.

## Reporting a vulnerability

Please report security problems privately, through GitHub's
[private vulnerability reporting](https://github.com/scalingthoughts/groundhog/security/advisories/new),
not in a public issue. Include the Groundhog version (`groundhog --version`),
the command and what happened. You should get a reply within a week.

Problems with the measurement itself, such as a way for an agent to read the
fix or to pass without a real solution, are welcome as ordinary issues
unless they also expose the machine running Groundhog.
