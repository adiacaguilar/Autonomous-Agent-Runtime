"""Run tool handlers in a separate, resource-limited process.

Compared with in-process tools (and ``timeout_s``, which only stops *waiting*), a sandboxed
tool:

* is **pre-empted**: the process is killed when the wall-clock timeout expires;
* runs under kernel resource limits set in the child (CPU seconds, address space, open
  files, file size). Soft and hard limits are both set, so the tool cannot raise them;
* gets a minimal environment (no inherited secrets) and runs Python in isolated mode (``-I``);
* can only communicate through a size-capped JSON result on stdout.

It is *not* a security sandbox against hostile native code: there is no filesystem, network
or syscall isolation. Use containers or a VM for that (see ROADMAP). Requires POSIX.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from agent_runtime.errors import AgentRuntimeError

_TARGET = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")


class SandboxError(AgentRuntimeError):
    """The sandboxed tool failed, was killed, or produced invalid output."""


class SandboxLimits(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    wall_seconds: float = Field(default=10.0, gt=0, le=3600)
    cpu_seconds: int | None = Field(default=5, ge=1)
    memory_bytes: int | None = Field(default=512 * 1024**2, ge=32 * 1024**2)
    open_files: int | None = Field(default=64, ge=16)
    file_size_bytes: int | None = Field(default=10 * 1024**2, ge=0)
    max_output_bytes: int = Field(default=1024**2, ge=1024)


def sandboxed(
    target: str,
    limits: SandboxLimits | None = None,
    *,
    python_path: Sequence[str] = (),
) -> Callable[[BaseModel], Any]:
    """Return a tool handler that runs ``target`` (``package.module:function``) out of process.

    The target receives the validated arguments as a plain ``dict`` and must return a
    JSON-serialisable value.
    """
    if not _TARGET.fullmatch(target):
        raise ValueError(f"target must look like 'package.module:function', got {target!r}")
    lim = limits or SandboxLimits()

    def handler(args: BaseModel) -> Any:
        payload = {
            "target": target,
            "args": args.model_dump(mode="json"),
            "limits": lim.model_dump(exclude={"wall_seconds", "max_output_bytes"}),
            "python_path": list(python_path),
        }
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONHASHSEED": "0"}
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-m", "agent_runtime._sandbox_worker"],
                input=json.dumps(payload).encode(),
                capture_output=True,
                timeout=lim.wall_seconds,
                env=env,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"sandboxed tool killed after {lim.wall_seconds}s") from exc
        if proc.returncode != 0:
            raise SandboxError(f"sandbox process exited with {_describe(proc.returncode)}")
        if len(proc.stdout) > lim.max_output_bytes:
            raise SandboxError(f"tool output exceeded {lim.max_output_bytes} bytes")
        try:
            result = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise SandboxError("sandbox produced invalid output") from exc
        if not result.get("ok"):
            raise SandboxError(str(result.get("error", "unknown error")))
        return result["output"]

    return handler


def _describe(code: int) -> str:
    if code < 0:
        import signal  # noqa: PLC0415

        try:
            return f"signal {signal.Signals(-code).name}"
        except ValueError:
            return f"signal {-code}"
    return f"code {code}"
