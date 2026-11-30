from __future__ import annotations

import itertools

import pytest

from agent_runtime import (
    AgentRuntime,
    CallTool,
    CancellationToken,
    FailureReason,
    Finish,
    InMemorySink,
    RunContext,
    RunState,
    RuntimeConfig,
    ScriptedPolicy,
    ToolRegistry,
)
from tests.conftest import FakeClock


def make_runtime(
    registry: ToolRegistry, clock: FakeClock, **cfg: float
) -> tuple[AgentRuntime, InMemorySink]:
    sink = InMemorySink()
    counter = itertools.count()
    rt = AgentRuntime(
        registry,
        config=RuntimeConfig.model_validate(cfg),
        sink=sink,
        clock=clock,
        id_factory=lambda: f"run-{next(counter)}",
    )
    return rt, sink


def test_successful_run_returns_output_and_full_event_trail(
    registry: ToolRegistry, clock: FakeClock
) -> None:
    rt, sink = make_runtime(registry, clock)
    policy = ScriptedPolicy([CallTool(tool="add", args={"a": 1, "b": 2}), Finish(output="done")])

    result = rt.run(policy, "add numbers")

    assert result.succeeded
    assert (result.output, result.steps, result.failure) == ("done", 2, None)
    assert [o.output for o in result.observations] == [3.0]
    assert [e.type for e in sink.events] == [
        "run.started",
        "tool.called",
        "tool.completed",
        "agent.finished",
        "run.finished",
    ]
    assert [e.seq for e in sink.events] == list(range(5))
    assert {e.run_id for e in sink.events} == {"run-0"}


def test_tool_argument_values_are_not_written_to_events(
    registry: ToolRegistry, clock: FakeClock
) -> None:
    rt, sink = make_runtime(registry, clock)
    rt.run(ScriptedPolicy([CallTool(tool="add", args={"a": 4242, "b": 1})]), "t")
    called = next(e for e in sink.events if e.type == "tool.called")
    assert called.payload["arg_keys"] == ["a", "b"]
    assert "4242" not in "".join(e.model_dump_json() for e in sink.events)


def test_step_budget_stops_a_policy_that_never_finishes(
    registry: ToolRegistry, clock: FakeClock
) -> None:
    class Forever:
        def decide(self, ctx: RunContext) -> CallTool:
            return CallTool(tool="add", args={"a": 1, "b": 1})

    rt, _ = make_runtime(registry, clock, max_steps=4)
    result = rt.run(Forever(), "loop")
    assert result.state is RunState.FAILED
    assert result.failure is FailureReason.STEP_BUDGET_EXHAUSTED
    assert result.steps == 4


def test_wall_clock_budget_is_enforced_between_steps(
    registry: ToolRegistry, clock: FakeClock
) -> None:
    class Slow:
        def decide(self, ctx: RunContext) -> CallTool:
            clock.advance(4.0)
            return CallTool(tool="add", args={"a": 1, "b": 1})

    rt, _ = make_runtime(registry, clock, max_wall_seconds=10.0)
    result = rt.run(Slow(), "slow")
    assert result.failure is FailureReason.WALL_CLOCK_EXCEEDED
    assert result.steps == 3  # 4s, 8s, 12s -> stopped before the 4th decision


def test_agent_can_recover_from_a_tool_error(registry: ToolRegistry, clock: FakeClock) -> None:
    rt, _ = make_runtime(registry, clock)
    policy = ScriptedPolicy(
        [
            CallTool(tool="divide", args={"a": 1, "b": 0}),
            CallTool(tool="divide", args={"a": 1, "b": 4}),
        ]
    )
    result = rt.run(policy, "divide")
    assert result.succeeded
    assert result.output == 0.25
    assert (result.observations[0].error or "").startswith("ZeroDivisionError:")


def test_consecutive_tool_errors_end_the_run(registry: ToolRegistry, clock: FakeClock) -> None:
    rt, _ = make_runtime(registry, clock, max_consecutive_tool_errors=2)
    policy = ScriptedPolicy(
        [
            CallTool(tool="boom"),
            CallTool(tool="add", args={"a": 1, "b": 1}),  # success resets the counter
            CallTool(tool="boom"),
            CallTool(tool="missing"),
            Finish(output="unreachable"),
        ]
    )
    result = rt.run(policy, "errors")
    assert result.failure is FailureReason.TOO_MANY_TOOL_ERRORS
    assert result.steps == 4
    assert result.detail == "unknown tool 'missing'"


def test_policy_exception_fails_the_run_instead_of_propagating(
    registry: ToolRegistry, clock: FakeClock
) -> None:
    class Broken:
        def decide(self, ctx: RunContext) -> Finish:
            raise ValueError("model returned garbage")

    rt, sink = make_runtime(registry, clock)
    result = rt.run(Broken(), "t")
    assert result.failure is FailureReason.POLICY_ERROR
    assert result.detail == "ValueError: model returned garbage"
    assert sink.events[-1].payload["state"] == "failed"


def test_cancellation_before_start(registry: ToolRegistry, clock: FakeClock) -> None:
    token = CancellationToken()
    token.cancel()
    rt, sink = make_runtime(registry, clock)
    result = rt.run(ScriptedPolicy([]), "t", cancel=token)
    assert result.state is RunState.CANCELLED
    assert result.steps == 0
    assert [e.type for e in sink.events] == ["run.finished"]


def test_cancellation_mid_run_is_honoured_at_next_step(
    registry: ToolRegistry, clock: FakeClock
) -> None:
    token = CancellationToken()

    class CancelAfterFirst:
        def decide(self, ctx: RunContext) -> CallTool:
            token.cancel()
            return CallTool(tool="add", args={"a": 1, "b": 1})

    rt, _ = make_runtime(registry, clock)
    result = rt.run(CancelAfterFirst(), "t", cancel=token)
    assert result.state is RunState.CANCELLED
    assert result.steps == 1
    assert len(result.observations) == 1


def test_policy_sees_tools_and_observations(registry: ToolRegistry, clock: FakeClock) -> None:
    seen: list[tuple[int, int, tuple[str, ...]]] = []

    class Inspecting:
        def decide(self, ctx: RunContext) -> CallTool | Finish:
            seen.append((ctx.step, len(ctx.observations), tuple(ctx.tools)))
            if ctx.step == 0:
                return CallTool(tool="add", args={"a": 1, "b": 1})
            return Finish(output=ctx.last.output if ctx.last else None)

    rt, _ = make_runtime(registry, clock)
    assert rt.run(Inspecting(), "t").output == 2.0
    assert seen == [(0, 0, ("add", "boom", "divide")), (1, 1, ("add", "boom", "divide"))]


@pytest.mark.parametrize("steps", [1, 2, 7])
def test_every_run_ends_with_exactly_one_terminal_event(
    registry: ToolRegistry, clock: FakeClock, steps: int
) -> None:
    rt, sink = make_runtime(registry, clock, max_steps=steps)
    rt.run(ScriptedPolicy([CallTool(tool="add", args={"a": 1, "b": 1})] * 10), "t")
    assert [e.type for e in sink.events].count("run.finished") == 1
    assert sink.events[-1].type == "run.finished"
