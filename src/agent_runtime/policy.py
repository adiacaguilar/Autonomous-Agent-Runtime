"""Policies decide the next action. The runtime is agnostic to how they decide.

A production policy would call a language model; :class:`ScriptedPolicy` replays a
fixed sequence and exists so the runtime can be tested and demonstrated
deterministically without any model dependency.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


class CallTool(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["call_tool"] = "call_tool"
    tool: str = Field(min_length=1, max_length=64)
    args: dict[str, Any] = Field(default_factory=dict)


class Finish(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    kind: Literal["finish"] = "finish"
    output: Any = None


Action = Annotated[CallTool | Finish, Field(discriminator="kind")]


@dataclass(frozen=True, slots=True)
class Observation:
    step: int
    action: CallTool
    ok: bool
    output: Any = None
    error: str | None = None


@dataclass(slots=True)
class RunContext:
    """Read-mostly view of a run handed to the policy on each step."""

    run_id: str
    task: str
    step: int = 0
    observations: list[Observation] = field(default_factory=list)
    tools: Sequence[str] = ()

    @property
    def last(self) -> Observation | None:
        return self.observations[-1] if self.observations else None


class Policy(Protocol):
    def decide(self, context: RunContext) -> CallTool | Finish:
        """Return the next action for this run. May raise; the runtime contains it."""


class ScriptedPolicy:
    """Returns pre-defined actions in order, then finishes with the last tool output."""

    def __init__(self, actions: Iterable[CallTool | Finish]) -> None:
        self._actions = list(actions)
        self._index = 0

    def decide(self, context: RunContext) -> CallTool | Finish:
        if self._index >= len(self._actions):
            last = context.last
            return Finish(output=last.output if last else None)
        action = self._actions[self._index]
        self._index += 1
        return action
