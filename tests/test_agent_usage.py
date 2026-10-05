"""#47: read tokens and cost from the agent's own structured output."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from groundhog import agents  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE = FIXTURES / "claude-code-result.json"


def test_claude_code_json_result():
    # Captured from Claude Code 2.1.276: claude -p ... --output-format json
    usage = agents.parse_usage(FIXTURE.read_text())
    assert usage is not None
    assert (usage.input_tokens, usage.cache_write_tokens, usage.cache_read_tokens, usage.output_tokens) == \
        (10, 8798, 21448, 66)
    assert usage.total_input_tokens == 10 + 8798 + 21448
    assert usage.cost_usd == 0.0200808


def test_real_stream_json_trace():
    # Captured from Claude Code 2.1.276 with --output-format stream-json --verbose;
    # the result event is not the last line.
    usage = agents.parse_usage((FIXTURES / "claude-code-stream.jsonl").read_text())
    assert usage.cost_usd == 0.076465 and usage.output_tokens == 855


def test_stream_json_takes_the_final_result_line():
    lines = [json.dumps({"type": "system", "subtype": "init"}),
             json.dumps({"type": "assistant", "message": {"content": "{not the result}"}}),
             FIXTURE.read_text().strip()]
    assert agents.parse_usage("\n".join(lines)).cost_usd == 0.0200808


def test_result_without_a_cost_keeps_tokens_and_leaves_cost_unknown():
    data = json.loads(FIXTURE.read_text())
    del data["total_cost_usd"]
    usage = agents.parse_usage(json.dumps(data))
    assert usage.output_tokens == 66 and usage.cost_usd is None


def test_plain_text_and_other_json_are_not_usage():
    assert agents.parse_usage("") is None
    assert agents.parse_usage("I fixed the bug.\nAll tests pass.") is None
    assert agents.parse_usage(json.dumps({"type": "message", "usage": {"input_tokens": 1}})) is None
    assert agents.parse_usage("{broken json") is None


def test_run_external_reads_usage_before_stderr_and_truncation(tmp_path):
    noisy = "x" * 30000
    cmd = f"cat {FIXTURE}; printf '%s' '{noisy}' >&2"
    run = agents.run_external(tmp_path, cmd, "p", "pytest", timeout=30)
    assert run.usage is not None and run.usage.cost_usd == 0.0200808


def test_the_claude_code_preset_asks_for_json():
    assert "--output-format stream-json --verbose" in agents.PRESETS["claude-code"].command
