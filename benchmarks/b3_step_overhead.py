"""B3. What does the runtime cost per step?

Runs a policy that calls a no-op tool until the step budget ends, so the time measured is the
kernel itself: budget checks, argument validation, event emission, observation bookkeeping.
Compared against calling the same handler directly in a loop. Five repeats; median reported.

Machine-dependent, so results go to ``results/timing/`` and CI checks only a ceiling.

    uv run python benchmarks/b3_step_overhead.py          # ~10 s
"""

from __future__ import annotations

import argparse
import pathlib
import statistics
import sys
import tempfile
import time
from collections.abc import Callable

from pydantic import BaseModel

from agent_runtime import (
    AgentRuntime,
    CallTool,
    EventSink,
    Finish,
    InMemorySink,
    JsonlSink,
    RunContext,
    RuntimeConfig,
    ToolRegistry,
)

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _common import write_timing

STEPS = 5_000
REPEATS = 5
MAX_STEP_US = 2_000.0  # --check ceiling, generous for shared CI runners


class Args(BaseModel):
    text: str


class Loop:
    def decide(self, context: RunContext) -> CallTool | Finish:
        return CallTool(tool="noop", args={"text": "x"})


def noop(args: Args) -> int:
    return len(args.text)


def per_step_us(make_sink: Callable[[pathlib.Path], EventSink], steps: int) -> float:
    reg = ToolRegistry()
    reg.tool("noop", Args)(noop)
    samples = []
    for i in range(REPEATS):
        with tempfile.TemporaryDirectory() as tmp:
            rt = AgentRuntime(
                reg,
                config=RuntimeConfig(max_steps=steps, max_wall_seconds=600),
                sink=make_sink(pathlib.Path(tmp) / f"{i}.jsonl"),
            )
            started = time.perf_counter()
            result = rt.run(Loop(), "overhead")
            samples.append((time.perf_counter() - started) / result.steps * 1e6)
    return statistics.median(samples)


def direct_us(steps: int) -> float:
    samples = []
    for _ in range(REPEATS):
        started = time.perf_counter()
        for _ in range(steps):
            noop(Args(text="x"))
        samples.append((time.perf_counter() - started) / steps * 1e6)
    return statistics.median(samples)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--steps", type=int, default=STEPS)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--no-write", action="store_true")
    opts = ap.parse_args(argv)

    timing = {
        "steps_per_run": opts.steps,
        "repeats": REPEATS,
        "direct_call_us": round(direct_us(opts.steps), 1),
        "in_memory_sink_us_per_step": round(per_step_us(lambda _: InMemorySink(), opts.steps), 1),
        "jsonl_sink_us_per_step": round(per_step_us(JsonlSink, opts.steps), 1),
    }
    for k, v in timing.items():
        print(f"{k:28} {v}")
    if not opts.no_write:
        write_timing("b3_step_overhead", timing)
    worst = max(timing["in_memory_sink_us_per_step"], timing["jsonl_sink_us_per_step"])
    if opts.check and worst > MAX_STEP_US:
        print(f"FAIL: {worst} us/step > {MAX_STEP_US}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
