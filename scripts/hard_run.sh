#!/usr/bin/env bash
# The run pre-registered in study/hard/preregistration.md: Claude Code with
# Sonnet 5 on 27 hard tasks, sandboxed, tests committed.
set -uo pipefail
REPOS_DIR="${REPOS_DIR:?set REPOS_DIR to the directory holding the clones}"
OUT=study/hard
mkdir -p "$OUT/logs"
AGENT='env -i HOME="$HOME" PATH="$PATH" USER="$USER" TERM=dumb claude -p {prompt} --permission-mode bypassPermissions --model claude-sonnet-5 --disallowedTools WebFetch WebSearch'

one() {
  python3 -m groundhog run "$REPOS_DIR/$1" \
      --models claude-code:sonnet-5 --agent-cmd "$AGENT" \
      --tasks "$OUT/tasks-$1.jsonl" --out "$OUT/sonnet-5-$1.jsonl" \
      --commit-tests --sandbox required --timeout 300 --agent-timeout 900 --resume \
      >> "$OUT/logs/sonnet-5-$1.log" 2>&1
  echo "done $1 $(date -u '+%H:%M:%S')"
}

( one attrs; one httpx ) &
( one click; one rich ) &
( one werkzeug; one marshmallow ) &
wait
echo "ALL DONE $(date -u '+%H:%M:%S')"
