---
layout: '../../layouts/PostLayout.astro'
title: 'Change Your Coding Agent Without Guessing'
description: "Can we switch Claude Code from Sonnet 5 to the cheaper Haiku 4.5? Replaying 36 real bug fixes before and after gave an answer, a failure the usual scoring misses, and a mistake in my own tool."
pubDate: '2026-09-XX'
tags: ['machine learning', 'evaluation', 'coding-agents', 'llm']
---

<!-- DRAFT. Numbers from study/casestudy/README.md and
     study/casestudy/committed/README.md. Before publishing:
     - pubDate
     - groundhog-eval on PyPI
     - scalingthoughts/groundhog public
     - the study link at the end resolves (Pages is off since the move
       to the scalingthoughts org) -->

Can we switch Claude Code from Sonnet 5 to Haiku 4.5, which costs half as much per token, without making it worse on real code? I replayed 36 real bug fixes from seven open-source Python projects against both, sandboxed so the agent couldn't look up the answer. Sonnet solved 36, Haiku 34: two tasks apart, which is too few to tell a real drop from luck. One of Haiku's two misses is the interesting one: it made the task's tests pass and broke two other tests, which most scoring would have counted as a fix. The switch saved 25%, not 50%, because Haiku used more tokens. And the first run pinned the blame for three misses on Haiku that belonged to my own tool, which a second run caught. Groundhog is the tool: it turns past bugs and features from your git history into replayable tests for your coding agent, so you can run the same real tasks before and after any change and see what got better, what got worse, and what broke.

## The question: can we use the cheaper model?

Everything below was written down and committed before the first run.

- **Tasks:** 36 past fixes from seven upstream repositories (click 8, httpx 8, werkzeug 4, attrs 4, jinja 4, marshmallow 4, rich 4), each re-checked on a fresh clone: its tests fail without the fix and pass with it.
- **The change:** Claude Code 2.1.276, identical flags, only `--model` differs: `claude-sonnet-5` vs `claude-haiku-4-5`.
- **No peeking:** every attempt ran in an OS sandbox that hides the repository's history and Groundhog's own files. Web tools off.
- **Design:** one attempt per task per model; which model goes first alternates by repository.
- **What would count as a real difference:** decided in advance. With Sonnet near 100%, at least 6 tasks had to flip, nearly all the same way.

| | Sonnet 5 | Haiku 4.5 | Haiku 4.5, first run |
|---|---:|---:|---:|
| Solved | **36/36** | **34/36** | 33/36 |
| Made the task's own tests pass | 36/36 | 35/36 | 35/36 |
| Broke other tests | 0 | 2 | 1 |
| Edited or reverted a test | 0 | 0 | 3 |
| Median time per task | 84s | 77s | 77s |
| Cost, API-equivalent | $11.35 | $8.50 | $9.25 |
| Cost per solved task | $0.32 | $0.25 | $0.28 |

The first two columns both had the task's tests delivered as a commit (more on why below); they ran separately, Haiku on 26 September and Sonnet on 5 October, rather than interleaved. Sonnet's first run, with the tests uncommitted, also solved 36/36 in 69 seconds median for $11.89.

**The answer is "no clear drop", and that's the honest one.** Two tasks flipped, both toward Sonnet. On 36 tasks that can't be separated from luck (the statistics say p = 0.5; the setup was designed knowing this could happen). A team deciding this on its own code would want 100 or more tasks, or several attempts per task. What Groundhog does give you is the two tasks to go and read:

- **attrs, "Expose converter as a decorator":** Haiku's change made the task's tests pass *and broke two tests that passed before*. A harness that only checks the task's own tests scores that as solved.
- **jinja, the async/trio task:** Haiku ran out of its 15-minute budget, having broken 13 passing tests along the way.

**The first run blamed Haiku for something that was my fault.** In the first run, Haiku lost three tasks the same way: Groundhog had handed it the task's new tests as uncommitted changes, and Haiku ran `git diff`, saw test changes it hadn't made, and reverted them with `git checkout`, `git restore` or `git stash`. Sonnet never did. It looked like a model habit worth warning people about. So I wrote down a second run changing only that one thing: the tests arrive as a commit instead. Haiku touched a test **zero** times. The "habit" was Groundhog's doing. The click task it had lost that way was now solved; the attrs and jinja tasks still failed, for the real reasons above. The table shows both runs. Since 0.3, committed tests are Groundhog's default, and `compare` warns if two runs were handed their tests differently.

**Cost didn't halve.** Haiku is half Sonnet's per-token price, but the run cost 25% less: $0.25 per solved task against $0.32. Haiku's sessions have a long, expensive tail. These runs predate Groundhog reading Claude Code's own cost report, so the figures come from the token counts in Claude Code's session logs, priced at API list rates ($2/$10 per million input/output tokens for Sonnet 5, $1/$5 for Haiku 4.5, cache writes at twice input, cache reads at a tenth). On a subscription, the real cost is plan usage, not dollars.

**The sandbox replication held.** The same 36 tasks had run with Sonnet 5 earlier that day *without* the sandbox and scored 35/36, with one attempt known to have read the fix off the disk (more below). Sandboxed, Sonnet scored 36/36.

## Why "the tests pass" isn't enough

Most harnesses call a task solved when the task's own tests pass (in SWE-bench terms, FAIL_TO_PASS). Here is what that lets through. The task was "add `count_words()`", the agent was qwen2.5-coder:7b through Ollama on an M1 Pro, and it made one tool call without reading the file first:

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

`count_words` is correct and its test passes. Nine other functions are gone. A harness that checks only the task's own tests records this as a solve.

Groundhog counts a fix only if the agent didn't fix one thing by breaking another, and didn't touch the tests. Across 174 attempts by five local models, all run on one 16 GB laptop for $0, that changes the scores unevenly:

```
MODEL                       F2P-ONLY    TRUE  OVERSTATED  COLLATERAL
openai:qwen3:8b                17/38   17/38           0           0
openai:qwen2.5-coder:14b        9/22    8/22       +5pts   1 broke 1
openai:qwen2.5-coder:7b         6/38    3/38       +8pts  3 broke 14
openai:llama3.1:latest          2/38    1/38       +3pts   1 broke 1
```

qwen3:8b never broke anything; qwen2.5-coder:7b broke something in half its "solves". Scored the usual way, the gap between them shrinks and the model that rewrites whole files looks better than it is. Every patch behind these rows is published.

The same record shows *how* agents work, which tells two setups apart even when both fail. These two local models both solved 0 of 8 httpx tasks:

```
HOW THEY WORKED               qwen2.5       qwen3
broke passing tests               25%         25%
harness error/timeout              0%         12%
median time                       49s        533s
median tool calls                   4           5
tool calls that errored           27%         48%
calls parsed from prose          100%          0%
```

## How a past fix becomes a test

Your history already holds the tests. Every commit that changed code and tests together is a candidate: the commit before it is the starting point, its code change is the known-good answer, and its new tests decide whether an attempt worked. A candidate is kept only if:

1. At the starting point, with only the new tests added, the tests **fail**.
2. With the real fix added too, they **pass**.
3. Optionally, both hold twice in a row (no flaky tests).

That throws out refactors (tests pass without the fix), test-only commits, and anything whose environment can't be rebuilt. Nothing is hand-labelled and nothing is judged by a model.

## Checking a change to your own agent

```bash
groundhog ab ~/src/myrepo --agent claude-code \
    --before "--model claude-sonnet-5" --after "--model claude-haiku-4-5"
```

The first time, that turns your history into tasks, which takes a while: every candidate's tests run several times. Then it runs both setups on the same tasks, taking turns so neither gets a quieter machine, and ends with the answer in words: who solved what, whether the difference is more than luck, and which tasks got worse or better and why. The statistics are underneath if you want them.

The change can be anything your agent command takes: the model, flags, allowed tools, an MCP config, extra instructions (for Claude Code, `--append-system-prompt-file` with a file kept outside the repo), or a different agent entirely. Because both runs use exactly the same tasks, Groundhog only has to look at the tasks where the two setups disagree, which is why 30 to 50 tasks are enough to catch a big regression. Add `--fail-on-regression` and the same command gates CI.

To try it before mining anything, use a task pack. The 117 medium and hard tasks from this study's follow-up, across all seven repositories, ship with Groundhog as packs, each with the record of how its tasks were validated:

```bash
groundhog packs
groundhog ab --pack attrs-pack --agent claude-code \
    --before "--model claude-sonnet-5" --after "--model claude-haiku-4-5"
```

The repository comes from the pack, and Groundhog checks the task file against the pack's hash before it runs.

## Things that went wrong

<!-- The writing standard asks for scars. These are real, and dated. -->

**The validity gate failed. Twice.** I pre-registered a "cripple test": the same model with its turn budget cut to one should score worse, or the harness isn't measuring agent work. The first attempt had no headroom (the uncrippled model scored 8%, so there was nothing to drop). The second showed a perfect effect (4 of 4 disagreeing tasks, all in the right direction) and still failed, because an exact McNemar test on 4 one-directional pairs can't go below p = 0.125. You need 6 to clear 0.05. Both failures were design errors visible before running, and both are in the report rather than quietly dropped.

**A frontier agent read the answer off the disk.** Giving Claude Code a shell and `--permission-mode bypassPermissions` meant it could run anything. Groundhog already hid future commits from the agent's own workspace. Then one attempt on attrs ran `find /`, found the upstream clone Groundhog had been pointed at, and diffed against the fix. Nobody told it to. External agents now run under the OS sandbox (`sandbox-exec` on macOS, `bwrap` on Linux) with the clone, the cache, the task file and earlier patches unreadable. A scripted agent that does nothing except try to steal the fix now scores 0 on every task. Without the sandbox, it solves tasks.

**The environment cache was silently choosing tasks.** Groundhog installed each repo in editable mode, which points Python at the latest checkout. For commits that *added* a new module, the old checkout didn't have it, so Python quietly loaded the future version, the tests passed "without the fix", and the task was rejected. Whether that happened depended on whether a leftover cache pointed at a deleted folder. The effect was to bias every task set against "add a new module" work. It's fixed, with a test that validates the same task on a cold cache and a warm one.

**The demo broke the day the sandbox landed.** Its scripted agents fetched their fixes from git history, which the new isolation correctly blocked, so for a few hours the ten-second demo showed every agent, honest one included, scoring 0/3. A test now requires the honest agent to win.

**I priced the cache wrong.** The first cost figures charged cache writes at 1.25 times input, the five-minute cache's rate. Once Groundhog recorded Claude Code's own cost for each attempt, 36 Sonnet attempts matched their token counts only at twice input, the one-hour cache Claude Code uses: within 1.5% every time, against 9 to 25% low before. Every dollar figure here was recomputed; the Haiku saving moved from 24% to 25%.

**And the case study's first run, above,** blamed a model for a harness artifact until a second run checked.

## Tradeoffs and limits

- **Narrow task shape.** Tasks are single commits with tests: small, well-specified changes. Groundhog can't tell you what fraction of a real backlog an agent can clear.
- **Small task sets need paired tests.** 36 tasks puts a 95% interval roughly ±15 points wide on a mid-range rate. That's why `compare` is paired and reports discordant counts, and why the report refuses to rank overlapping intervals.
- **Validation costs time, not money.** Mining is seconds. Validation rebuilds each repo's environment and runs every candidate's tests at least twice; repos needing services or native builds need `--test-cmd` and `--env-cmd`. The packs skip this for seven repositories.
- **The packs don't separate frontier models.** In a follow-up, Sonnet 5 solved all 27 hard tasks it was given. They are good at catching a regression like Haiku's attrs miss, but a leaderboard of strong agents needs harder tasks than single-commit fixes.
- **File-scope PASS_TO_PASS by default.** Watching only the task's own test files is cheap but can miss damage elsewhere; `--p2p-scope full` watches the whole suite at a multiple of the runtime.
- **The sandbox has edges.** It can't hide copies of the repo Groundhog doesn't know about (`--sandbox-deny` adds them), or the public repository on the network. For public repos, recent commits remain findable online; private repos are the strongest case.
- **Recency isn't contamination-proof.** Mining commits after a model's cutoff helps, but no local model publishes a cutoff precise enough to test it, so the study didn't claim it.

## Try it

```bash
uvx groundhog-eval demo                                   # ten seconds, no key, no network
groundhog bench --pack click-pack --agent claude-code     # 44 ready tasks, the agent you use
groundhog bench <your repo> --models ollama:qwen3:8b      # your own code, $0 on a laptop
```

Code, both case study runs, the study, every patch, and every pre-registration: [github.com/scalingthoughts/groundhog](https://github.com/scalingthoughts/groundhog). The study report is at [scalingthoughts.com/groundhog/study.html](https://scalingthoughts.com/groundhog/study.html).

If you're about to change your agent setup, a model, a prompt, a tool, I'd like to hear whether this answers "did that help?" on your code. Issues are open.
