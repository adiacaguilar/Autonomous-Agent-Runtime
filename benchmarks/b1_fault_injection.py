"""B1. Do the runtime's guarantees hold under adversarial policies and faulty tools?

Differential fault injection. A seeded generator produces runs with random budgets and a
random script of moves, many of them faults: tools that raise, unknown tools, malformed and
oversized arguments, an injected argument key, a policy that raises, cancellation mid-run,
and tools that consume (virtual) wall-clock time. Each run executes on the real
``AgentRuntime``; an independent ~40-line reference model predicts what *should* happen. Every
run is checked against ten invariants (see ``INVARIANTS``).

Then the harness is pointed at deliberately broken copies of the runtime (mutants), one
plausible bug each. A mutant is "killed" if at least one invariant fires. This answers the
question the headline number cannot: would this harness notice if the guarantees broke?

Fully deterministic (seeded RNG, fake clock, counter run ids): CI re-runs it and fails if
``results/b1_fault_injection.json`` changes.

    uv run python benchmarks/b1_fault_injection.py            # ~1 min
    uv run python benchmarks/b1_fault_injection.py --runs 500 # quick look
"""

from __future__ import annotations

import argparse
import importlib.util
import inspect
import json
import logging
import pathlib
import random
import sys
import types
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from agent_runtime import (
    AgentRuntime,
    CallTool,
    CancellationToken,
    Finish,
    InMemorySink,
    RunContext,
    RuntimeConfig,
    ToolRegistry,
)

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _common import write_result

SEED = 20261217
RUNS = 10_000
CANARY = "CANARY-7f3a"  # planted in argument values; must never appear in the event log
SRC = pathlib.Path(inspect.getfile(AgentRuntime)).resolve().parent

INVARIANTS = {
    "no_exception_escapes": "run() returns a RunResult whatever the policy or tools do",
    "state_matches_reference": "terminal state equals the reference model's",
    "failure_reason_matches_reference": "failure reason equals the reference model's",
    "steps_match_reference": "number of policy decisions equals the reference model's",
    "steps_within_budget": "steps <= max_steps",
    "events_match_reference": "event type sequence equals the reference model's",
    "single_terminal_event": "seq is 0..n-1 and run.finished occurs exactly once, last",
    "invalid_args_never_reach_tool": "no tool handler ever receives unvalidated arguments",
    "arg_values_never_logged": "no argument value appears in any event",
    "observations_match_tool_calls": "one observation per tool call, with the right ok flag",
}

# Move kinds and their relative weights in generated scripts.
MOVES: dict[str, int] = {
    "ok": 25,  # valid call to a well-behaved tool
    "tool_raises": 8,  # valid call; the tool raises
    "unknown_tool": 6,
    "bad_arg_type": 4,
    "missing_arg": 4,
    "extra_arg": 4,  # an injected key the args model forbids
    "oversized_arg": 3,  # violates max_length
    "slow_tool": 10,  # valid call that consumes 1-30 s of virtual time
    "cancel": 3,  # caller cancels while the tool runs
    "finish": 6,
    "policy_raises": 3,
}
FAULTS = set(MOVES) - {"ok", "slow_tool", "finish"}
TOOL_ERROR_MOVES = {"tool_raises", "unknown_tool", "bad_arg_type", "missing_arg", "extra_arg",
                    "oversized_arg"}  # fmt: skip


# ---------------------------------------------------------------------------- tools
class EchoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=10_000)


class SlowArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: int = Field(ge=0, le=3600)


class NoteArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = ""


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@dataclass
class Harness:
    clock: FakeClock = field(default_factory=FakeClock)
    cancel: CancellationToken = field(default_factory=CancellationToken)
    handler_violations: int = 0
    cancel_on_next_echo: bool = False

    def echo(self, args: Any) -> str:
        ok = isinstance(args, EchoArgs)
        text = getattr(args, "text", None)
        if not (ok and isinstance(text, str) and len(text) <= 10_000):
            self.handler_violations += 1
        if self.cancel_on_next_echo:
            self.cancel.cancel()
            self.cancel_on_next_echo = False
        return "echoed"

    def slow(self, args: Any) -> str:
        if not isinstance(args, SlowArgs) or not isinstance(args.seconds, int):
            self.handler_violations += 1
            return "?"
        self.clock.now += args.seconds
        return f"slept {args.seconds}"

    def boom(self, args: Any) -> None:
        if not isinstance(args, NoteArgs):
            self.handler_violations += 1
        raise RuntimeError("tool failure injected")

    def registry(self, registry_cls: type[ToolRegistry]) -> ToolRegistry:
        reg = registry_cls()
        reg.tool("echo", EchoArgs)(self.echo)
        reg.tool("slow", SlowArgs)(self.slow)
        reg.tool("boom", NoteArgs)(self.boom)
        return reg


# ---------------------------------------------------------------------------- scenario
@dataclass(frozen=True)
class Move:
    kind: str
    seconds: int = 0
    variant: int = 0


@dataclass(frozen=True)
class Scenario:
    max_steps: int
    max_errors: int
    max_wall: float
    pre_cancelled: bool
    moves: tuple[Move, ...]


def generate(rng: random.Random) -> Scenario:
    kinds, weights = zip(*MOVES.items(), strict=True)
    moves = tuple(
        Move(kind=k, seconds=rng.randint(1, 30), variant=rng.randint(0, 2))
        for k in rng.choices(kinds, weights, k=rng.randint(0, 15))
    )
    return Scenario(
        max_steps=rng.randint(1, 12),
        max_errors=rng.randint(1, 4),
        max_wall=rng.choice([10.0, 30.0, 1000.0]),
        pre_cancelled=rng.random() < 0.02,
        moves=moves,
    )


def action_for(move: Move) -> CallTool | Finish:  # noqa: PLR0911 - one per move kind
    secret = f"{CANARY}-{move.variant}"
    match move.kind:
        case "ok" | "cancel":
            return CallTool(tool="echo", args={"text": secret})
        case "tool_raises":
            return CallTool(tool="boom", args={"note": secret})
        case "unknown_tool":
            return CallTool(tool="delete_everything", args={"path": secret})
        case "bad_arg_type":
            return CallTool(
                tool="echo", args={"text": [[secret], {"v": secret}, 12345][move.variant]}
            )
        case "missing_arg":
            return CallTool(tool="echo", args={"txt": secret})
        case "extra_arg":
            return CallTool(tool="echo", args={"text": "hi", "system_override": secret})
        case "oversized_arg":
            return CallTool(tool="echo", args={"text": secret + "x" * 10_000})
        case "slow_tool":
            return CallTool(tool="slow", args={"seconds": move.seconds})
        case "finish":
            return Finish(output="done")
    raise AssertionError(move.kind)


class AdversarialPolicy:
    def __init__(self, moves: tuple[Move, ...], harness: Harness) -> None:
        self._moves = moves
        self._harness = harness
        self._i = 0

    def decide(self, context: RunContext) -> CallTool | Finish:
        if self._i >= len(self._moves):
            return Finish(output="script exhausted")
        move = self._moves[self._i]
        self._i += 1
        if move.kind == "policy_raises":
            raise RuntimeError("policy failure injected")
        if move.kind == "cancel":
            self._harness.cancel_on_next_echo = True
        return action_for(move)


# ---------------------------------------------------------------------------- reference
@dataclass
class Expected:
    state: str
    failure: str | None
    steps: int
    events: list[str]
    tool_ok: list[bool]


def reference(s: Scenario) -> Expected:  # noqa: PLR0911 - one return per terminal condition
    """What the runtime must do, written independently of runtime.py."""
    if s.pre_cancelled:
        return Expected("cancelled", None, 0, ["run.finished"], [])
    events: list[str] = ["run.started"]
    tool_ok: list[bool] = []
    steps = errors = 0
    elapsed = 0
    cancelled = False

    def end(state: str, failure: str | None, *extra: str) -> Expected:
        return Expected(state, failure, steps, [*events, *extra, "run.finished"], tool_ok)

    while True:
        if cancelled:
            return end("cancelled", None)
        if elapsed > s.max_wall:
            return end("failed", "wall_clock_exceeded")
        if steps >= s.max_steps:
            return end("failed", "step_budget_exhausted")
        move = s.moves[steps] if steps < len(s.moves) else Move("finish")
        if move.kind == "policy_raises":
            return end("failed", "policy_error")
        steps += 1
        if move.kind == "finish":
            return end("succeeded", None, "agent.finished")
        events += ["tool.called", "tool.completed"]
        ok = move.kind not in TOOL_ERROR_MOVES
        tool_ok.append(ok)
        if move.kind == "slow_tool":
            elapsed += move.seconds
        cancelled = cancelled or move.kind == "cancel"
        errors = 0 if ok else errors + 1
        if errors >= s.max_errors:
            return end("failed", "too_many_tool_errors")


# ---------------------------------------------------------------------------- checking
def check(
    s: Scenario, runtime_cls: type[AgentRuntime], registry_cls: type[ToolRegistry], run_no: int
) -> tuple[list[str], int, int]:
    """Run one scenario; return (violated invariants, steps, tool calls)."""
    h = Harness()
    if s.pre_cancelled:
        h.cancel.cancel()
    sink = InMemorySink()
    rt = runtime_cls(
        h.registry(registry_cls),
        config=RuntimeConfig(
            max_steps=s.max_steps,
            max_consecutive_tool_errors=s.max_errors,
            max_wall_seconds=s.max_wall,
        ),
        sink=sink,
        clock=h.clock,
        id_factory=lambda: f"run-{run_no}",
    )
    exp = reference(s)
    try:
        res = rt.run(AdversarialPolicy(s.moves, h), task="fault injection", cancel=h.cancel)
    except Exception:  # noqa: BLE001 - this is the thing being measured
        return ["no_exception_escapes"], 0, 0

    types_ = [e.type for e in sink.events]
    failure = res.failure.value if res.failure is not None else None
    checks = {
        "state_matches_reference": res.state.value == exp.state,
        "failure_reason_matches_reference": failure == exp.failure,
        "steps_match_reference": res.steps == exp.steps,
        "steps_within_budget": res.steps <= s.max_steps,
        "events_match_reference": types_ == exp.events,
        "single_terminal_event": [e.seq for e in sink.events] == list(range(len(types_)))
        and types_.count("run.finished") == 1
        and types_[-1] == "run.finished",
        "invalid_args_never_reach_tool": h.handler_violations == 0,
        "arg_values_never_logged": all(CANARY not in e.model_dump_json() for e in sink.events),
        "observations_match_tool_calls": [o.ok for o in res.observations] == exp.tool_ok,
    }
    return [name for name, ok in checks.items() if not ok], res.steps, len(res.observations)


def campaign(
    scenarios: list[Scenario],
    runtime_cls: type[AgentRuntime] = AgentRuntime,
    registry_cls: type[ToolRegistry] = ToolRegistry,
) -> dict[str, Any]:
    violations: Counter[str] = Counter()
    first: dict[str, int] = {}
    steps = calls = failing_runs = 0
    for i, s in enumerate(scenarios):
        broken, n_steps, n_calls = check(s, runtime_cls, registry_cls, i)
        steps += n_steps
        calls += n_calls
        failing_runs += bool(broken)
        for name in broken:
            violations[name] += 1
            first.setdefault(name, i)
    return {
        "violations": {k: violations.get(k, 0) for k in INVARIANTS},
        "runs_with_violation_first_seen": dict(sorted(first.items())),
        "runs_with_any_violation": failing_runs,
        "steps": steps,
        "tool_calls": calls,
    }


# ---------------------------------------------------------------------------- mutants
@dataclass(frozen=True)
class Mutant:
    name: str
    bug: str
    module: str  # "runtime" or "tools"
    old: str
    new: str


MUTANTS = [
    Mutant("step_budget_off_by_one", "allows max_steps + 1 decisions", "runtime",
           "ctx.step >= self.config.max_steps", "ctx.step > self.config.max_steps"),
    Mutant("error_streak_not_reset", "a success does not reset the consecutive-error count",
           "runtime", "consecutive_errors = 0 if result.ok else",
           "consecutive_errors = consecutive_errors if result.ok else"),
    Mutant("error_budget_off_by_one", "allows max_consecutive_tool_errors + 1 failures",
           "runtime", "consecutive_errors >= self.config.max_consecutive_tool_errors",
           "consecutive_errors > self.config.max_consecutive_tool_errors"),
    Mutant("wall_clock_unchecked", "wall-clock budget never enforced", "runtime",
           "self._clock() - started > self.config.max_wall_seconds",
           "self._clock() - started > self.config.max_wall_seconds * 1e9"),
    Mutant("cancel_ignored_mid_run", "cancellation only honoured before the first step",
           "runtime", "        if cancel is not None and cancel.cancelled:\n            return (",
           "        if False:\n            return ("),
    Mutant("policy_errors_escape", "a raising policy crashes the caller", "runtime",
           "except Exception as exc:  # policy faults", "except ArithmeticError as exc:  #"),
    Mutant("arg_values_logged", "tool.called events include argument values", "runtime",
           "arg_keys=sorted(action.args))", "arg_keys=sorted(action.args), args=action.args)"),
    Mutant("finish_event_skipped", "successful runs emit no run.finished", "runtime",
           "return finish(RunState.SUCCEEDED, output=action.output)",
           "return RunResult(run_id, RunState.SUCCEEDED, action.output, ctx.step, ())"),
    Mutant("validation_skipped", "tool arguments are not validated", "tools",
           "args = tool.args_model.model_validate(dict(raw_args))",
           "args = tool.args_model.model_construct(**dict(raw_args))"),
    Mutant("tool_errors_escape", "a raising tool crashes the run", "tools",
           "except Exception as exc:  # noqa: BLE001 - tool failures",
           "except ArithmeticError as exc:  # noqa: BLE001 - tool failures"),
    Mutant("unknown_tool_escapes", "an unknown tool name raises instead of failing the call",
           "tools", "        except ToolNotFoundError as exc:\n            return ToolResult",
           "        except ArithmeticError as exc:\n            return ToolResult"),
]  # fmt: skip


def load_mutant(m: Mutant) -> tuple[type[AgentRuntime], type[ToolRegistry]]:
    source = (SRC / f"{m.module}.py").read_text(encoding="utf-8")
    if source.count(m.old) != 1:
        raise SystemExit(f"mutant {m.name}: target text not found exactly once in {m.module}.py")
    name = f"_mutant_{m.name}"
    spec = importlib.util.spec_from_loader(name, loader=None)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert isinstance(module, types.ModuleType)
    sys.modules[name] = module
    exec(compile(source.replace(m.old, m.new), f"<{name}>", "exec"), module.__dict__)  # noqa: S102
    runtime_cls: type[AgentRuntime] = getattr(module, "AgentRuntime", AgentRuntime)
    registry_cls: type[ToolRegistry] = getattr(module, "ToolRegistry", ToolRegistry)
    return runtime_cls, registry_cls


# ---------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> dict[str, Any]:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--runs", type=int, default=RUNS)
    ap.add_argument("--no-write", action="store_true", help="print only; do not update results")
    opts = ap.parse_args(argv)
    logging.disable(logging.CRITICAL)  # mutant modules have no NullHandler; keep output clean

    rng = random.Random(SEED)
    scenarios = [generate(rng) for _ in range(opts.runs)]
    injected: Counter[str] = Counter(m.kind for s in scenarios for m in s.moves)
    expected = [reference(s) for s in scenarios]

    real = campaign(scenarios)
    mutants = {}
    for m in MUTANTS:
        r = campaign(scenarios, *load_mutant(m))
        fired = {k: v for k, v in r["violations"].items() if v}
        mutants[m.name] = {
            "bug": m.bug,
            "killed": bool(fired),
            "runs_detecting": r["runs_with_any_violation"],
            "invariants_fired": fired,
        }

    result = {
        "seed": SEED,
        "runs": opts.runs,
        "invariants": INVARIANTS,
        "workload": {
            "policy_decisions": real["steps"],
            "tool_calls": real["tool_calls"],
            "moves_scripted": dict(sorted(injected.items())),
            "fault_moves_scripted": sum(v for k, v in injected.items() if k in FAULTS),
            "pre_cancelled_runs": sum(s.pre_cancelled for s in scenarios),
            "terminal_outcomes": dict(
                sorted(Counter(f"{e.state}/{e.failure or '-'}" for e in expected).items())
            ),
        },
        "real_runtime": {
            "violations": real["violations"],
            "runs_with_any_violation": real["runs_with_any_violation"],
        },
        "mutation": {
            "mutants": len(MUTANTS),
            "killed": sum(v["killed"] for v in mutants.values()),
            "by_mutant": mutants,
        },
    }
    if not opts.no_write:
        write_result("b1_fault_injection", result)
    w = result["workload"]
    print(
        f"B1: {opts.runs:,} runs, {w['policy_decisions']:,} policy decisions, "
        f"{w['tool_calls']:,} tool calls, {w['fault_moves_scripted']:,} fault moves scripted"
    )
    print(
        f"real runtime: {result['real_runtime']['runs_with_any_violation']} runs with a violation"
    )
    print(f"mutants killed: {result['mutation']['killed']}/{len(MUTANTS)}")
    for name, v in mutants.items():
        status = "killed" if v["killed"] else "SURVIVED"
        print(
            f"  {status:8} {name:26} {v['runs_detecting']:>6} runs  {sorted(v['invariants_fired'])}"
        )
    print(json.dumps(result["workload"]["terminal_outcomes"]))
    return result


if __name__ == "__main__":
    main()
