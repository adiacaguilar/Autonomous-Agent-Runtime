"""Run tool handlers in a separate, resource-limited process.

Compared with in-process tools (and ``timeout_s``, which only stops *waiting*), a sandboxed
tool:

* is **pre-empted**: the process is killed when the wall-clock timeout expires;
* runs in its own session (process group). The whole group is killed when the tool returns
  or times out, so processes the tool started do not outlive it;
* runs under kernel resource limits set in the child (CPU seconds, address space, open
  files, file size). Soft and hard limits are both set, so the tool cannot raise them;
* gets a minimal environment (no inherited secrets) and runs Python in isolated mode (``-I``);
* can only communicate through a size-capped JSON result on stdout.

It is *not* a security sandbox against hostile native code: there is no filesystem, network
or syscall isolation, and a process that deliberately leaves the group (``setsid``) escapes
the group kill. Use containers or a VM for that (see ROADMAP). Requires POSIX.
"""

from __future__ import annotations

import contextlib
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from agent_runtime.errors import AgentRuntimeError

_TARGET = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")
# The worker is run by file path, not as ``-m agent_runtime._sandbox_worker``: importing the
# package would import pydantic in every child, roughly 6x the cost of the call itself.
# ``runpy.run_path`` on a file does not add its directory to ``sys.path``.
_WORKER = str(pathlib.Path(__file__).with_name("_sandbox_worker.py"))
_BOOTSTRAP = "import runpy, sys; runpy.run_path(sys.argv[1], run_name='__main__')"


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
        proc = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            [sys.executable, "-I", "-c", _BOOTSTRAP, _WORKER],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
        try:
            stdout, _ = proc.communicate(json.dumps(payload).encode(), timeout=lim.wall_seconds)
        except subprocess.TimeoutExpired as exc:
            _kill_group(proc.pid)
            proc.communicate()  # reap; pipes close once the group is dead
            raise TimeoutError(f"sandboxed tool killed after {lim.wall_seconds}s") from exc
        finally:
            # Kill anything the tool left running in its group, even after a normal return.
            _kill_group(proc.pid)
        if proc.returncode != 0:
            raise SandboxError(f"sandbox process exited with {_describe(proc.returncode)}")
        if len(stdout) > lim.max_output_bytes:
            raise SandboxError(f"tool output exceeded {lim.max_output_bytes} bytes")
        try:
            result = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise SandboxError("sandbox produced invalid output") from exc
        if not result.get("ok"):
            raise SandboxError(str(result.get("error", "unknown error")))
        return result["output"]

    return handler


def _kill_group(pgid: int) -> None:
    """SIGKILL every process in the tool's process group; a no-op once the group is gone."""
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGKILL)


def _describe(code: int) -> str:
    if code < 0:
        try:
            return f"signal {signal.Signals(-code).name}"
        except ValueError:
            return f"signal {-code}"
    return f"code {code}"
