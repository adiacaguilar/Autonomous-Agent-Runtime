"""Run lifecycle as an explicit finite-state machine.

    PENDING ──start──► RUNNING ──► SUCCEEDED
       │                  ├──────► FAILED
       └──cancel──► CANCELLED ◄────┘ (cancel)

Terminal states have no outgoing transitions. Every transition is recorded with the
monotonic time at which it happened, so a run's history can be audited after the fact.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from agent_runtime.errors import InvalidTransitionError


class RunState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"

    @property
    def is_terminal(self) -> bool:
        return not ALLOWED_TRANSITIONS[self]


ALLOWED_TRANSITIONS: dict[RunState, frozenset[RunState]] = {
    RunState.PENDING: frozenset({RunState.RUNNING, RunState.CANCELLED}),
    RunState.RUNNING: frozenset({RunState.SUCCEEDED, RunState.FAILED, RunState.CANCELLED}),
    RunState.SUCCEEDED: frozenset(),
    RunState.FAILED: frozenset(),
    RunState.CANCELLED: frozenset(),
}


@dataclass(frozen=True, slots=True)
class Transition:
    source: RunState
    target: RunState
    at: float


@dataclass(slots=True)
class Lifecycle:
    """Tracks the current state of one run and enforces legal transitions."""

    clock: Callable[[], float]
    state: RunState = RunState.PENDING
    history: list[Transition] = field(default_factory=list)

    def transition(self, target: RunState) -> Transition:
        if target not in ALLOWED_TRANSITIONS[self.state]:
            raise InvalidTransitionError(f"cannot transition {self.state} -> {target}")
        record = Transition(self.state, target, self.clock())
        self.history.append(record)
        self.state = target
        return record
