"""Sandboxed tools in real child processes."""

from __future__ import annotations

import pathlib
import sys
import time

import pytest
from pydantic import BaseModel

from agent_runtime import AgentRuntime, CallTool, ScriptedPolicy, Tool, ToolRegistry
from agent_runtime.sandbox import SandboxLimits, sandboxed

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX resource limits")
ROOT = str(pathlib.Path(__file__).resolve().parents[2])


class Numbers(BaseModel):
    a: float = 0
    b: float = 0


class MB(BaseModel):
    mb: int


def tool(name: str, fn: str, model: type[BaseModel] = Numbers, **limits: float) -> ToolRegistry:
    reg = ToolRegistry()
    lim = SandboxLimits.model_validate(limits)
    reg.register(
        Tool(
            name,
            "",
            model,
            sandboxed(f"tests.sandbox_fixtures.tools:{fn}", lim, python_path=[ROOT]),
        )
    )
    return reg


def test_result_round_trips_as_json() -> None:
    assert tool("add", "add").invoke("add", {"a": 2, "b": 3}).output == 5.0


def test_wall_clock_timeout_kills_the_process() -> None:
    started = time.monotonic()
    result = tool("sleep", "sleep_forever", wall_seconds=0.5).invoke("sleep", {})
    assert result.error == "TimeoutError: sandboxed tool killed after 0.5s"
    assert time.monotonic() - started < 5


def test_cpu_limit_stops_a_busy_loop() -> None:
    result = tool("spin", "spin", wall_seconds=30, cpu_seconds=1).invoke("spin", {})
    assert not result.ok
    assert "SIGXCPU" in (result.error or "") or "SIGKILL" in (result.error or "")


@pytest.mark.skipif(sys.platform == "darwin", reason="RLIMIT_AS is not enforced on macOS")
def test_memory_limit_prevents_large_allocations() -> None:
    reg = tool("alloc", "allocate", MB, memory_bytes=256 * 1024**2)
    assert reg.invoke("alloc", {"mb": 16}).ok
    big = reg.invoke("alloc", {"mb": 1024})
    assert big.error == "SandboxError: MemoryError: "


def test_child_environment_is_minimal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
    env = tool("env", "environment").invoke("env", {}).output
    assert "OPENAI_API_KEY" not in env
    assert set(env) <= {"PATH", "PYTHONHASHSEED", "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}


@pytest.mark.parametrize(
    ("fn", "expected"),
    [
        ("fail", "SandboxError: ValueError: tool failed on purpose"),
        ("huge", "SandboxError: tool output exceeded 1048576 bytes"),
        ("hard_exit", "SandboxError: sandbox process exited with code 7"),
        ("calls_exit", "SandboxError: SystemExit: 3"),
    ],
)
def test_failures_become_tool_errors(fn: str, expected: str) -> None:
    assert tool(fn, fn).invoke(fn, {}).error == expected


def test_unserialisable_output_is_stringified() -> None:
    assert tool("u", "unserialisable").invoke("u", {}).output == "{1, 2, 3}"


def test_invalid_target_spec() -> None:
    with pytest.raises(ValueError, match="must look like"):
        sandboxed("os.system; rm -rf /")


def test_agent_run_survives_a_runaway_sandboxed_tool() -> None:
    reg = tool("spin", "spin", wall_seconds=0.5)
    policy = ScriptedPolicy([CallTool(tool="spin"), CallTool(tool="spin")])
    result = AgentRuntime(reg).run(policy, "t")
    assert result.observations[0].error == "TimeoutError: sandboxed tool killed after 0.5s"
    assert result.steps == 3  # agent continued after the killed tool and finished


class Spawn(BaseModel):
    marker: str
    delay: float


@pytest.mark.parametrize(("fn", "wall"), [("spawn_and_hang", 0.5), ("spawn_and_return", 5.0)])
def test_child_processes_do_not_outlive_the_tool(
    fn: str, wall: float, tmp_path: pathlib.Path
) -> None:
    marker = tmp_path / "marker"
    reg = tool("spawn", fn, Spawn, wall_seconds=wall)
    reg.invoke("spawn", {"marker": str(marker), "delay": 1.0})
    time.sleep(2.0)
    assert not marker.exists(), "a process started by the tool survived the tool"
