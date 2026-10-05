"""#75: the CI example in docs/ci.md stays valid and safe."""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "ci" / "ab-on-agent-config.yml"


def test_example_parses_and_has_the_safe_shape():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(EXAMPLE.read_text())
    triggers = doc.get("on", doc.get(True))  # YAML 1.1 reads a bare `on` key as True
    assert set(triggers) == {"pull_request"}, "never pull_request_target"
    assert set(triggers["pull_request"]["paths"]) == {"CLAUDE.md", "AGENTS.md", ".claude/**"}
    assert doc["permissions"] == {"contents": "read"}
    job = doc["jobs"]["ab"]
    assert "head.repo.full_name == github.repository" in job["if"], "fork PRs are skipped, not failed"
    steps = {s.get("name", s.get("uses")): s for s in job["steps"]}
    checkout = next(s for s in job["steps"] if s.get("uses", "").startswith("actions/checkout"))
    assert checkout["with"]["fetch-depth"] == 0


def test_example_text():
    text = EXAMPLE.read_text()
    run = text.split("groundhog ab .", 1)[1].split("env:", 1)[0]
    for flag in ("--sandbox required", "--fail-on-regression", "--json", "--sample", "--seed", "--files"):
        assert flag in run
    assert "pull_request_target:" not in text
    secrets = {line.split("secrets.")[1].split("}")[0].strip() for line in text.splitlines() if "secrets." in line}
    assert secrets == {"ANTHROPIC_API_KEY"}, "no secrets beyond the agent's API key"
    assert "bubblewrap" in text and "upload-artifact" in text and "actions/cache" in text


def test_docs_document_every_exit_code_and_summary_field():
    from groundhog import ab
    docs = (ROOT / "docs" / "ci.md").read_text()
    for code in (ab.EXIT_OK, ab.EXIT_REGRESSION, ab.EXIT_ERROR):
        assert f"| {code} |" in docs
    assert ab.SCHEMA in docs
    for field in ("status", "verdict", "labels", "commands", "files", "task_set", "arms", "sandbox", "flips", "compare"):
        assert f"`{field}`" in docs, field
