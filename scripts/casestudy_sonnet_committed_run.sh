#!/usr/bin/env bash
# Pre-registered in study/casestudy/sonnet-committed-preregistration.md: the
# case study's Sonnet arm again, with the task's tests committed.
set -uo pipefail
REPOS_DIR="${REPOS_DIR:?set REPOS_DIR to the directory holding the clones}"
OUT=study/casestudy/committed
mkdir -p "$OUT/logs"
AGENT='env -i HOME="$HOME" PATH="$PATH" USER="$USER" TERM=dumb claude -p {prompt} --permission-mode bypassPermissions --model claude-sonnet-5 --disallowedTools WebFetch WebSearch'

one() {
  python3 -m groundhog run "$REPOS_DIR/$1" \
      --models claude-code:sonnet-5-committed --agent-cmd "$AGENT" \
      --tasks "study/casestudy/tasks-$1.jsonl" \
      --out "$OUT/sonnet-5-committed-$1.jsonl" \
      --commit-tests --sandbox required --timeout 300 --agent-timeout 900 --resume \
      >> "$OUT/logs/sonnet-5-committed-$1.log" 2>&1
  echo "done $1 $(date -u '+%H:%M:%S')"
}

# Same three lanes as the case study.
( one click; one werkzeug; one attrs ) &
( one httpx; one marshmallow ) &
( one jinja; one rich ) &
wait
echo "ALL DONE $(date -u '+%H:%M:%S')"
