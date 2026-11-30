"""Autonomous Agent Runtime: deterministic, budgeted execution of tool-using agents."""

from agent_runtime.config import RuntimeConfig
from agent_runtime.errors import (
    AgentRuntimeError,
    InvalidTransitionError,
    ToolNotFoundError,
    ToolRegistrationError,
)
from agent_runtime.events import Event, EventSink, InMemorySink, JsonlSink
from agent_runtime.lifecycle import Lifecycle, RunState
from agent_runtime.policy import (
    Action,
    CallTool,
    Finish,
    Observation,
    Policy,
    RunContext,
    ScriptedPolicy,
)
from agent_runtime.runtime import AgentRuntime, CancellationToken, FailureReason, RunResult
from agent_runtime.tools import Tool, ToolRegistry, ToolResult

__version__ = "0.1.0"

__all__ = [
    "Action",
    "AgentRuntime",
    "AgentRuntimeError",
    "CallTool",
    "CancellationToken",
    "Event",
    "EventSink",
    "FailureReason",
    "Finish",
    "InMemorySink",
    "InvalidTransitionError",
    "JsonlSink",
    "Lifecycle",
    "Observation",
    "Policy",
    "RunContext",
    "RunResult",
    "RunState",
    "RuntimeConfig",
    "ScriptedPolicy",
    "Tool",
    "ToolNotFoundError",
    "ToolRegistrationError",
    "ToolRegistry",
    "ToolResult",
    "__version__",
]
