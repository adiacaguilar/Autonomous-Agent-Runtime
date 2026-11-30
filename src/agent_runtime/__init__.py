"""Autonomous Agent Runtime: deterministic, budgeted execution of tool-using agents."""

import logging

from agent_runtime.config import RuntimeConfig
from agent_runtime.errors import (
    AgentRuntimeError,
    InvalidTransitionError,
    ToolNotFoundError,
    ToolRegistrationError,
)
from agent_runtime.events import Event, EventSink, InMemorySink, JsonlSink
from agent_runtime.lifecycle import Lifecycle, RunState
from agent_runtime.policies.llm import ChatFn, LLMPolicy, PolicyOutputError, parse_action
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

__version__ = "0.2.0"

# Library etiquette: emit nothing unless the host application configures logging.
logging.getLogger(__name__).addHandler(logging.NullHandler())

__all__ = [
    "Action",
    "AgentRuntime",
    "AgentRuntimeError",
    "CallTool",
    "CancellationToken",
    "ChatFn",
    "Event",
    "EventSink",
    "FailureReason",
    "Finish",
    "InMemorySink",
    "InvalidTransitionError",
    "JsonlSink",
    "LLMPolicy",
    "Lifecycle",
    "Observation",
    "Policy",
    "PolicyOutputError",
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
    "parse_action",
]
