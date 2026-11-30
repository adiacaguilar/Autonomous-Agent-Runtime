"""Run tools out of process: results flow back, runaway tools are killed.

uv run python examples/sandboxed_agent.py
"""

import pathlib
import time

from pydantic import BaseModel, Field

from agent_runtime import AgentRuntime, CallTool, Finish, ScriptedPolicy, Tool, ToolRegistry
from agent_runtime.sandbox import SandboxLimits, sandboxed

HERE = str(pathlib.Path(__file__).resolve().parent)


class Text(BaseModel):
    text: str = Field(max_length=10_000)


class Nothing(BaseModel):
    pass


limits = SandboxLimits(wall_seconds=1.0, cpu_seconds=2, memory_bytes=256 * 1024**2)
registry = ToolRegistry()
registry.register(
    Tool(
        "word_stats",
        "Count words.",
        Text,
        sandboxed("sandbox_tools:word_stats", limits, python_path=[HERE]),
    )
)
registry.register(
    Tool(
        "runaway",
        "Never returns.",
        Nothing,
        sandboxed("sandbox_tools:runaway", limits, python_path=[HERE]),
    )
)

policy = ScriptedPolicy(
    [
        CallTool(tool="word_stats", args={"text": "the agent runs the tool in a sandbox"}),
        CallTool(tool="runaway"),
        Finish(output="done"),
    ]
)
started = time.monotonic()
result = AgentRuntime(registry).run(policy, "demonstrate the sandbox")
for o in result.observations:
    print(f"step {o.step}: {o.action.tool} -> {o.output if o.ok else o.error}")
print(
    f"state={result.state} in {time.monotonic() - started:.1f}s; runaway tool killed, run continued"
)
