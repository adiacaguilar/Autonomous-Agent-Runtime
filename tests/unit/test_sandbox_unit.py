import io
import json
import pathlib
import resource
import subprocess
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from agent_runtime import _sandbox_worker
from agent_runtime.sandbox import SandboxError, SandboxLimits, _describe, sandboxed


class Empty(BaseModel):
    pass


def fake_run(stdout: bytes, code: int = 0):  # type: ignore[no-untyped-def]
    def run(*_: Any, **__: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess([], code, stdout=stdout, stderr=b"")

    return run


def test_invalid_json_from_child(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", fake_run(b"not json"))
    with pytest.raises(SandboxError, match="invalid output"):
        sandboxed("m:f")(Empty())


def test_error_without_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", fake_run(json.dumps({"ok": False}).encode()))
    with pytest.raises(SandboxError, match="unknown error"):
        sandboxed("m:f")(Empty())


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
