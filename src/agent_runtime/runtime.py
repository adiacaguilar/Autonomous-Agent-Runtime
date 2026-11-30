"""The run loop: ask the policy for an action, execute it, record the result, repeat.

Invariants enforced here, independently of policy behaviour:

* a run performs at most ``config.max_steps`` policy decisions;
* a run never continues past ``config.max_wall_seconds`` (checked between steps);
* ``config.max_consecutive_tool_errors`` failed tool calls in a row end the run;
* an exception raised by the policy ends the run as FAILED, never as an uncaught crash;
* cancellation is honoured at every step boundary;
* every run ends in exactly one terminal state, and emits ``run.finished``.

Tool calls are synchronous; a single long-running tool call can therefore overrun the
wall-clock budget by its own duration. Pre-emptive tool timeouts are on the roadmap.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from agent_runtime.config import RuntimeConfig
from agent_runtime.events import Event, EventSink, InMemorySink
from agent_runtime.lifecycle import Lifecycle, RunState
from agent_runtime.policy import CallTool, Finish, Observation, Policy, RunContext
from agent_runtime.tools import ToolRegistry

logger = logging.getLogger(__name__)


class FailureReason(StrEnum):
    STEP_BUDGET_EXHAUSTED = "step_budget_exhausted"
    WALL_CLOCK_EXCEEDED = "wall_clock_exceeded"
    TOO_MANY_TOOL_ERRORS = "too_many_tool_errors"
    POLICY_ERROR = "policy_error"


class CancellationToken:
    """Thread-safe flag a caller can set to stop a run at the next step boundary."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()


@dataclass(frozen=True, slots=True)
class RunResult:
    run_id: str
    state: RunState
    output: Any
    steps: int
    observations: tuple[Observation, ...]
    failure: FailureReason | None = None
    detail: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.state is RunState.SUCCEEDED


class AgentRuntime:
    def __init__(
        self,
        tools: ToolRegistry,
        config: RuntimeConfig | None = None,
        sink: EventSink | None = None,
        clock: Callable[[], float] = time.monotonic,
        id_factory: Callable[[], str] = lambda: uuid.uuid4().hex,
    ) -> None:
        self.tools = tools
        self.config = config or RuntimeConfig()
        self.sink: EventSink = sink if sink is not None else InMemorySink()
        self._clock = clock
        self._id_factory = id_factory

    def run(self, policy: Policy, task: str, cancel: CancellationToken | None = None) -> RunResult:
        run_id = self._id_factory()
        started = self._clock()
        seq = 0

        def emit(event_type: str, **payload: Any) -> None:
            nonlocal seq
            elapsed = max(0.0, self._clock() - started)
            self.sink.emit(
                Event(run_id=run_id, seq=seq, elapsed_s=elapsed, type=event_type, payload=payload)
            )
            seq += 1

        lifecycle = Lifecycle(clock=self._clock)
        ctx = RunContext(run_id=run_id, task=task, tools=tuple(self.tools.names()))
        consecutive_errors = 0

        def finish(
            state: RunState,
            output: Any = None,
            failure: FailureReason | None = None,
            detail: str | None = None,
        ) -> RunResult:
            lifecycle.transition(state)
            emit(
                "run.finished",
                state=state.value,
                steps=ctx.step,
                failure=failure.value if failure else None,
                detail=detail,
            )
            logger.info(
                "run finished",
                extra={"run_id": run_id, "state": state.value, "steps": ctx.step},
            )
            return RunResult(
                run_id=run_id,
                state=state,
                output=output,
                steps=ctx.step,
                observations=tuple(ctx.observations),
                failure=failure,
                detail=detail,
            )

        if cancel is not None and cancel.cancelled:
            return finish(RunState.CANCELLED, detail="cancelled before start")

        lifecycle.transition(RunState.RUNNING)
        emit("run.started", task_chars=len(task), tools=list(ctx.tools))

        while True:
            stop = self._check_limits(ctx, started, cancel)
            if stop is not None:
                return finish(*stop)

            try:
                action = policy.decide(ctx)
            except Exception as exc:  # policy faults must not crash the host
                logger.warning("policy raised", extra={"run_id": run_id}, exc_info=True)
                return finish(
                    RunState.FAILED,
                    failure=FailureReason.POLICY_ERROR,
                    detail=f"{type(exc).__name__}: {exc}",
                )
            ctx.step += 1

            if isinstance(action, Finish):
                emit("agent.finished", step=ctx.step)
                return finish(RunState.SUCCEEDED, output=action.output)

            # Argument *values* are deliberately not logged: they may carry sensitive data.
            emit("tool.called", step=ctx.step, tool=action.tool, arg_keys=sorted(action.args))
            result = self.tools.invoke(action.tool, action.args)
            emit(
                "tool.completed", step=ctx.step, tool=action.tool, ok=result.ok, error=result.error
            )
            ctx.observations.append(
                _observe(ctx.step, action, result.ok, result.output, result.error)
            )

            consecutive_errors = 0 if result.ok else consecutive_errors + 1
            if consecutive_errors >= self.config.max_consecutive_tool_errors:
                return finish(
                    RunState.FAILED,
                    failure=FailureReason.TOO_MANY_TOOL_ERRORS,
                    detail=result.error,
                )

    def _check_limits(
        self, ctx: RunContext, started: float, cancel: CancellationToken | None
    ) -> tuple[RunState, None, None, str] | tuple[RunState, None, FailureReason] | None:
        """Return the terminal (state, output, failure[, detail]) if the run must stop now."""
        if cancel is not None and cancel.cancelled:
            return (RunState.CANCELLED, None, None, "cancelled by caller")
        if self._clock() - started > self.config.max_wall_seconds:
            return (RunState.FAILED, None, FailureReason.WALL_CLOCK_EXCEEDED)
        if ctx.step >= self.config.max_steps:
            return (RunState.FAILED, None, FailureReason.STEP_BUDGET_EXHAUSTED)
        return None


def _observe(step: int, action: CallTool, ok: bool, output: Any, error: str | None) -> Observation:
    return Observation(step=step, action=action, ok=ok, output=output, error=error)
