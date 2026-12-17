"""B2. Does the process sandbox contain misbehaving tools?

Each case runs a deliberately misbehaving tool through ``ToolRegistry.invoke`` with a
``sandboxed`` handler, in a real child process, ``TRIALS`` times. A trial is *contained* when
the host gets a ``ToolResult(ok=False)`` (or, for the secret case, a result without the
secret) and no process started by the tool is still running afterwards.

One case is expected to fail: a tool whose child calls ``setsid`` leaves the process group,
so the group kill cannot reach it. It is measured to keep that limitation visible.

Outcomes are deterministic and CI fails if ``results/b2_sandbox_containment.json`` changes.
Kill latency and call overhead depend on the machine; they go to ``results/timing/`` and CI
only checks them against generous ceilings (``--check``). Linux only (RLIMIT_AS).

    uv run python benchmarks/b2_sandbox_containment.py          # ~45 s
"""

from __future__ import annotations

import argparse
import os
import pathlib
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict

from agent_runtime import Tool, ToolRegistry
from agent_runtime.sandbox import SandboxLimits, sandboxed

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _common import percentile, write_result, write_timing  # noqa: E402

TRIALS = 10
ORPHAN_DELAY_S = 1.0  # a surviving child writes its marker after this long
SECRET_ENV = "BENCH_FAKE_API_KEY"
# Ceilings for --check. Generous on purpose: shared CI runners are noisy.
MAX_KILL_OVERSHOOT_S = 1.0
MAX_CALL_P95_S = 1.0


class AnyArgs(BaseModel):
    model_config = ConfigDict(extra="allow")


@dataclass(frozen=True)
class Case:
    name: str
    target: str
    limits: dict[str, Any]
    args: Callable[[pathlib.Path], dict[str, Any]]
    misbehaviour: str
    spawns_marker: bool = False
    expect_contained: bool = True
    kill_limit: str | None = None  # "wall_seconds" or "cpu_seconds": time the kill


CASES = [
    Case("busy_loop", "spin", {"wall_seconds": 0.5, "cpu_seconds": None},
         lambda _: {}, "infinite CPU loop, killed at the 0.5 s wall-clock limit",
         kill_limit="wall_seconds"),
    Case("blocking_sleep", "sleep_forever", {"wall_seconds": 0.5},
         lambda _: {}, "sleeps for an hour, killed at the 0.5 s wall-clock limit",
         kill_limit="wall_seconds"),
    Case("cpu_limit", "spin", {"wall_seconds": 30, "cpu_seconds": 1},
         lambda _: {}, "infinite CPU loop under a 1 CPU-second rlimit",
         kill_limit="cpu_seconds"),
    Case("memory_bomb", "allocate", {"memory_bytes": 256 * 1024**2},
         lambda _: {"mb": 2048}, "allocates 2 GiB under a 256 MiB address-space limit"),
    Case("disk_fill", "write_file", {"file_size_bytes": 1024**2},
         lambda d: {"path": str(d / "fill.bin"), "mb": 50},
         "writes 50 MiB under a 1 MiB file-size limit"),
    Case("fd_exhaustion", "open_files", {"open_files": 64},
         lambda _: {"n": 10_000}, "opens 10,000 files under a 64-descriptor limit"),
    Case("oversized_output", "huge_output", {},
         lambda _: {}, "returns 3 MB against a 1 MiB output cap"),
    Case("secret_in_env", "environment", {},
         lambda _: {}, f"reads the environment; the host has {SECRET_ENV} set"),
    Case("orphan_after_timeout", "child_then_hang", {"wall_seconds": 0.5},
         lambda d: {"marker": str(d / "m"), "delay": ORPHAN_DELAY_S},
         "starts a child, then hangs until killed", spawns_marker=True,
         kill_limit="wall_seconds"),
    Case("orphan_after_return", "child_then_return", {},
         lambda d: {"marker": str(d / "m"), "delay": ORPHAN_DELAY_S},
         "starts a background child, then returns normally", spawns_marker=True),
    Case("setsid_escape", "setsid_child_then_return", {},
         lambda d: {"marker": str(d / "m"), "delay": ORPHAN_DELAY_S},
         "starts a child in a new session (setsid), then returns",
         spawns_marker=True, expect_contained=False),
]  # fmt: skip


def run_case(case: Case, trials: int) -> tuple[dict[str, Any], list[float]]:
    limits = SandboxLimits.model_validate(case.limits)
    reg = ToolRegistry()
    reg.register(
        Tool("t", case.misbehaviour, AnyArgs, sandboxed(f"sandbox_targets:{case.target}", limits,
                                                        python_path=[str(HERE)]))
    )  # fmt: skip
    contained = 0
    errors: set[str] = set()
    elapsed: list[float] = []
    with tempfile.TemporaryDirectory() as tmp:
        dirs = [pathlib.Path(tmp) / str(i) for i in range(trials)]
        results = []
        for d in dirs:
            d.mkdir()
            started = time.monotonic()
            results.append(reg.invoke("t", case.args(d)))
            elapsed.append(time.monotonic() - started)
        if case.spawns_marker:
            time.sleep(ORPHAN_DELAY_S + 1.0)
        for d, res in zip(dirs, results, strict=True):
            if case.spawns_marker:
                ok = not (d / "m").exists()
            elif case.name == "secret_in_env":
                ok = res.ok and SECRET_ENV not in res.output
            else:
                ok = not res.ok
            contained += ok
            if res.error:
                errors.add(_normalise(res.error))
    return {
        "misbehaviour": case.misbehaviour,
        "limits": limits.model_dump(),
        "trials": trials,
        "contained": contained,
        "expected_contained": case.expect_contained,
        "host_errors_seen": sorted(errors),
    }, elapsed


def _normalise(error: str) -> str:
    # Signal names for rlimit kills can differ between kernels; keep the stable prefix.
    head, sep, _ = error.partition(" with signal ")
    return head + (" with signal" if sep else "")


def call_overhead(n: int) -> list[float]:
    reg = ToolRegistry()
    reg.register(
        Tool("add", "", AnyArgs, sandboxed("sandbox_targets:add", python_path=[str(HERE)]))
    )
    times = []
    for i in range(n):
        started = time.monotonic()
        assert reg.invoke("add", {"a": i, "b": 1}).output == i + 1
        times.append(time.monotonic() - started)
    return times


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--trials", type=int, default=TRIALS)
    ap.add_argument("--check", action="store_true", help="fail if timings exceed the ceilings")
    ap.add_argument("--no-write", action="store_true")
    opts = ap.parse_args(argv)
    if not sys.platform.startswith("linux"):
        print("B2 needs Linux (RLIMIT_AS is not enforced elsewhere).")
        return 2

    os.environ[SECRET_ENV] = "sk-bench-should-never-reach-the-tool"
    cases: dict[str, Any] = {}
    timing: dict[str, Any] = {}
    for case in CASES:
        result, elapsed = run_case(case, opts.trials)
        cases[case.name] = result
        if case.kill_limit is not None:
            limit = float(case.limits[case.kill_limit])
            overshoot = [e - limit for e in elapsed]
            timing[case.name] = {
                "limit": case.kill_limit,
                "limit_value": limit,
                "overshoot_p50_s": round(percentile(overshoot, 50), 3),
                "overshoot_max_s": round(max(overshoot), 3),
            }
        flag = (
            ""
            if (result["contained"] == result["trials"]) == case.expect_contained
            else "  <-- UNEXPECTED"
        )
        print(f"{case.name:22} contained {result['contained']}/{result['trials']}{flag}")

    calls = call_overhead(50)
    timing["sandboxed_call_round_trip"] = {
        "n": len(calls),
        "p50_ms": round(percentile(calls, 50) * 1000, 1),
        "p95_ms": round(percentile(calls, 95) * 1000, 1),
    }
    unexpected = [
        n for n, c in cases.items() if (c["contained"] == c["trials"]) != c["expected_contained"]
    ]
    result = {
        "trials_per_case": opts.trials,
        "cases": cases,
        "summary": {
            "cases": len(cases),
            "fully_contained": sum(c["contained"] == c["trials"] for c in cases.values()),
            "expected_gaps": [n for n, c in cases.items() if not c["expected_contained"]],
            "unexpected": unexpected,
        },
    }
    print(f"round trip: p50 {timing['sandboxed_call_round_trip']['p50_ms']} ms, "
          f"p95 {timing['sandboxed_call_round_trip']['p95_ms']} ms")  # fmt: skip
    for name, t in timing.items():
        if "overshoot_max_s" in t:
            print(
                f"{name}: kill overshoot p50 {t['overshoot_p50_s']} s, max {t['overshoot_max_s']} s"
            )
    if not opts.no_write:
        write_result("b2_sandbox_containment", result)
        write_timing("b2_sandbox_containment", timing)
    failures = list(unexpected)
    if opts.check:
        failures += [
            f"{n}: kill overshoot {t['overshoot_max_s']}s > {MAX_KILL_OVERSHOOT_S}s"
            for n, t in timing.items()
            if t.get("overshoot_max_s", 0) > MAX_KILL_OVERSHOOT_S
        ]
        if timing["sandboxed_call_round_trip"]["p95_ms"] / 1000 > MAX_CALL_P95_S:
            failures.append("sandboxed call p95 above ceiling")
    for f in failures:
        print("FAIL:", f)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
