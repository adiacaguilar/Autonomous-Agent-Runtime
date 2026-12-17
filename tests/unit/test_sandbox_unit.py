import io
import json
import os
import pathlib
import resource
import signal
import subprocess
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from agent_runtime import _sandbox_worker
from agent_runtime.sandbox import SandboxError, SandboxLimits, _describe, _kill_group, sandboxed


class Empty(BaseModel):
    pass


class FakePopen:
    """Stands in for the child process; unit tests never spawn one."""

    pid = 424242

    def __init__(self, stdout: bytes, code: int = 0, *, hang: bool = False) -> None:
        self._stdout, self.returncode, self._hang = stdout, code, hang
        self.communicate_calls = 0

    def __call__(self, *_: Any, **kwargs: Any) -> "FakePopen":
        assert kwargs["start_new_session"] is True  # the group kill depends on it
        return self

    def communicate(self, _input: bytes | None = None, timeout: float | None = None) -> Any:
        self.communicate_calls += 1
        if self._hang and self.communicate_calls == 1:
            raise subprocess.TimeoutExpired("python", timeout or 0)
        return self._stdout, b""


@pytest.fixture
def killed(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "killpg", lambda pgid, sig: calls.append((pgid, sig)))
    return calls


def test_invalid_json_from_child(
    monkeypatch: pytest.MonkeyPatch, killed: list[tuple[int, int]]
) -> None:
    monkeypatch.setattr(subprocess, "Popen", FakePopen(b"not json"))
    with pytest.raises(SandboxError, match="invalid output"):
        sandboxed("m:f")(Empty())


def test_error_without_message(
    monkeypatch: pytest.MonkeyPatch, killed: list[tuple[int, int]]
) -> None:
    monkeypatch.setattr(subprocess, "Popen", FakePopen(json.dumps({"ok": False}).encode()))
    with pytest.raises(SandboxError, match="unknown error"):
        sandboxed("m:f")(Empty())


def test_group_is_killed_after_a_normal_return(
    monkeypatch: pytest.MonkeyPatch, killed: list[tuple[int, int]]
) -> None:
    out = json.dumps({"ok": True, "output": 1}).encode()
    monkeypatch.setattr(subprocess, "Popen", FakePopen(out))
    assert sandboxed("m:f")(Empty()) == 1
    assert killed == [(FakePopen.pid, signal.SIGKILL)]


def test_group_is_killed_on_timeout(
    monkeypatch: pytest.MonkeyPatch, killed: list[tuple[int, int]]
) -> None:
    proc = FakePopen(b"", hang=True)
    monkeypatch.setattr(subprocess, "Popen", proc)
    with pytest.raises(TimeoutError, match=r"killed after 0\.1s"):
        sandboxed("m:f", SandboxLimits(wall_seconds=0.1))(Empty())
    assert (FakePopen.pid, signal.SIGKILL) in killed
    assert proc.communicate_calls == 2  # the killed child is reaped


def test_kill_group_tolerates_a_vanished_group(monkeypatch: pytest.MonkeyPatch) -> None:
    def gone(*_: Any) -> None:
        raise ProcessLookupError

    monkeypatch.setattr(os, "killpg", gone)
    _kill_group(1)  # no exception


def test_describe_exit_codes() -> None:
    assert _describe(3) == "code 3"
    assert _describe(-9) == "signal SIGKILL"
    assert _describe(-999) == "signal 999"


def test_limits_validation() -> None:
    with pytest.raises(ValidationError):
        SandboxLimits(wall_seconds=0)
    with pytest.raises(ValidationError):
        SandboxLimits(memory_bytes=1024)


def test_worker_main_in_process(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple[int, tuple[int, int]]] = []

    def fake_setrlimit(which: int, value: tuple[int, int]) -> None:
        if which == resource.RLIMIT_AS:
            raise ValueError("unsupported here")
        calls.append((which, value))

    monkeypatch.setattr(resource, "setrlimit", fake_setrlimit)  # never limit the test process
    root = str(pathlib.Path(__file__).resolve().parents[2])
    cases: list[tuple[str, dict[str, Any], dict[str, Any]]] = [
        ("tests.sandbox_fixtures.tools:add", {"a": 1, "b": 2}, {"ok": True, "output": 3.0}),
        (
            "tests.sandbox_fixtures.tools:fail",
            {},
            {"ok": False, "error": "ValueError: tool failed on purpose"},
        ),
    ]
    for target, args, expect in cases:
        payload = {
            "target": target,
            "args": args,
            "python_path": [root],
            "limits": {
                "cpu_seconds": 5,
                "memory_bytes": 10**9,
                "open_files": None,
                "file_size_bytes": 0,
            },
        }
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        _sandbox_worker.main()
        out = json.loads(capsys.readouterr().out)
        assert {k: out[k] for k in expect} == expect
        assert out["limits_applied"] == [
            "cpu_seconds",
            "file_size_bytes",
        ]  # AS rejected, files unset
    assert (resource.RLIMIT_CPU, (5, 5)) in calls  # soft == hard
