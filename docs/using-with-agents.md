# Running Groundhog from a coding agent

A user may ask their coding agent to "check whether switching to Haiku hurts
us" or "test this CLAUDE.md change". This page is for that agent. It's also a
checklist for people who'd rather run things by hand. To change Groundhog's
own code, read [AGENTS.md](../AGENTS.md) instead.

## Before running anything

1. **Run `groundhog doctor`** and read it. It says whether a sandbox, the
   agent's binary and any API keys are available. Don't start without a
   sandbox (`sandbox-exec` or `bwrap`): an agent with a shell can read the
   real fix from disk. Pass `--sandbox required` so a missing one stops the
   run instead of only warning.
2. **Agree on the question in words.** "Does the new CLAUDE.md make Claude
   Code worse on our repo?" maps to one `ab` command. "Is it better?" usually
   needs more tasks than a repository has. Say so before spending anything
   (see 4).
3. **Get approval for the spend.** Every attempt is a full agent session. A
   36-task, one-attempt `ab` run with Claude Code cost about $9 to $12 per
   side in our case study, and repeats multiply it. Ask before any run that
   uses paid API calls or a subscription's usage, and say the estimate.
4. **Size the run first**, as a pilot of 6 tasks × 2 attempts per side:

   ```bash
   groundhog ab <repo> --agent claude-code --before "..." --after "..." \
       --plan --min-effect 10
   ```

   It prints how many tasks and repeats are needed to detect a 10-point
   change, with time and cost. If the repository can't supply that many
   tasks, tell the user what the run can and can't detect before running it.

## Running

- Prefer `ab` over hand-assembling `mine`/`validate`/`run`/`compare`: it pins
  the task set, takes turns between the two sides, refuses to mix results
  from different setups, and resumes if interrupted.
- Long runs outlive a session. Start them detached (for example under
  `nohup`) with output to a log file, and check the log rather than
  restarting.
- Don't run Groundhog on code you don't trust. Validation runs the
  repository's own install and test suite on the machine.
- If a run is interrupted, run the same command again: it resumes. `--fresh`
  throws away earlier results; use it only when the user agrees.

## Reporting back

Report what `ab` printed, in its words:

- **The verdict and its interval.** "No clear difference" is not "no
  difference": quote the "reliably detects only changes of about N points"
  line beside it.
- **The tasks that flipped**, with why the losing side failed (broke other
  tests, edited a test, timed out). These are the useful part of a small
  run, and the user should read them.
- **Cost and time per side**, including any "unknown" or "≥" (a lower
  bound), unchanged.
- **Anything Groundhog warned about:** an unsandboxed agent, an unverified
  agent preset, a model it couldn't measure, mixed setups.

Don't:

- round "p = 0.06" into "significant", or call a null result proof of no
  effect;
- drop tasks, attempts or failed runs to make the result cleaner;
- rerun until a result looks good and report only that run;
- treat behaviour-table differences (tool calls, time) as the verdict. They
  are secondary, and time in particular is heavy-tailed.

## Commands to start from

```bash
# Model switch
groundhog ab <repo> --agent claude-code \
    --before "--model claude-sonnet-5" --after "--model claude-haiku-4-5" \
    --sandbox required

# CLAUDE.md / AGENTS.md / .claude change, by git ref
groundhog ab <repo> --agent claude-code \
    --files CLAUDE.md,.claude --before-files main --after-files my-branch \
    --sandbox required --sample 30 --seed 1

# No repository of your own: a bundled task pack
groundhog ab --pack attrs-pack --agent claude-code --before "..." --after "..."
```

Full flag reference: [commands.md](commands.md). The statistics behind the
verdict: [ab-statistics.md](ab-statistics.md).
