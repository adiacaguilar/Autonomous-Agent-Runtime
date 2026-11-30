import threading
import time

import pytest

from agent_runtime import Tool, ToolRegistrationError, ToolRegistry
from tests.conftest import Empty


def test_fast_tool_within_timeout_succeeds() -> None:
    reg = ToolRegistry()
    reg.register(Tool("fast", "", Empty, lambda _: "done", timeout_s=1.0))
    assert reg.invoke("fast", {}).output == "done"


def test_slow_tool_times_out_without_blocking_the_caller() -> None:
    release = threading.Event()
    reg = ToolRegistry()

    @reg.tool("hang", Empty, timeout_s=0.05)
    def hang(_: Empty) -> str:
        release.wait(5)
        return "late"

    started = time.monotonic()
    result = reg.invoke("hang", {})
    elapsed = time.monotonic() - started
    release.set()
    assert not result.ok
    assert result.error == "TimeoutError: tool exceeded 0.05s"
    assert elapsed < 1.0


def test_exceptions_inside_timed_tools_are_preserved() -> None:
    reg = ToolRegistry()

    @reg.tool("bad", Empty, timeout_s=1.0)
    def bad(_: Empty) -> None:
        raise KeyError("missing")

    assert reg.invoke("bad", {}).error == "KeyError: 'missing'"


@pytest.mark.parametrize("timeout", [0.0, -1.0])
def test_non_positive_timeouts_are_rejected(timeout: float) -> None:
    with pytest.raises(ToolRegistrationError, match="timeout_s must be positive"):
        ToolRegistry().register(Tool("t", "", Empty, lambda _: None, timeout_s=timeout))
