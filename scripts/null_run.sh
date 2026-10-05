#!/usr/bin/env bash
# Pre-registered in study/null/preregistration.md: groundhog ab with the same
# setup on both sides (A/A), 36 case-study tasks x 5 attempts per arm.
set -uo pipefail
REPOS_DIR="${REPOS_DIR:?set REPOS_DIR to the directory holding the clones}"
OUT=study/null
mkdir -p "$OUT/logs"
AGENT='env -i HOME="$HOME" PATH="$PATH" USER="$USER" TERM=dumb claude -p {prompt} --permission-mode bypassPermissions --output-format json --model claude-sonnet-5 --disallowedTools WebFetch WebSearch'

one() {
  python3 -m groundhog ab "$REPOS_DIR/$1" \
      --before-cmd "$AGENT" --after-cmd "env GROUNDHOG_ARM=b $AGENT" \
      --labels sonnet-a,sonnet-b --tasks "study/casestudy/tasks-$1.jsonl" \
      --out-dir "$OUT/$1" --repeats 5 --min-effect 10 \
      --sandbox required --timeout 300 --agent-timeout 900 --no-color \
      >> "$OUT/logs/$1.log" 2>&1
  echo "done $1 $(date -u '+%H:%M:%S')"
}

# Same three lanes as the case study.
( one click; one werkzeug; one attrs ) &
( one httpx; one marshmallow ) &
( one jinja; one rich ) &
wait
echo "ALL DONE $(date -u '+%H:%M:%S')"
