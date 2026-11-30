"""Drive the CLI as a user would: in a subprocess, through the real entry point."""

import json
import os
import pathlib
import subprocess
import sys

from agent_runtime import __version__

CLI = [sys.executable, "-m", "agent_runtime"]


def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = {**os.environ, **(env or {})}
    return subprocess.run(
        [*CLI, *args], capture_output=True, text=True, timeout=30, check=False, env=merged
    )


def test_version() -> None:
    proc = run("--version")
    assert proc.returncode == 0
    assert proc.stdout.strip() == f"agent-runtime {__version__}"


def test_demo_succeeds_and_writes_event_log(tmp_path: pathlib.Path) -> None:
    log = tmp_path / "events.jsonl"
    proc = run("demo", "--events", str(log))
    assert proc.returncode == 0, proc.stderr
    summary = json.loads(proc.stdout)
    assert summary["state"] == "succeeded"
    assert summary["steps"] == 3
    lines = log.read_text().splitlines()
    assert json.loads(lines[-1])["type"] == "run.finished"


def test_demo_fails_cleanly_when_budget_too_small() -> None:
    proc = run("demo", env={"AGENT_RUNTIME_MAX_STEPS": "1"})
    assert proc.returncode == 1
    assert json.loads(proc.stdout)["failure"] == "step_budget_exhausted"


def test_invalid_configuration_exits_2() -> None:
    proc = run("demo", env={"AGENT_RUNTIME_MAX_STEPS": "zero"})
    assert proc.returncode == 2
    assert "invalid configuration" in proc.stderr


def test_tools_lists_json_schema() -> None:
    proc = run("tools")
    assert proc.returncode == 0
    assert [t["name"] for t in json.loads(proc.stdout)] == ["add", "multiply"]
