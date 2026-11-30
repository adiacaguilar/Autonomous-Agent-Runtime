"""Minimal embedding example: register a tool, run a scripted policy, inspect the result.

uv run python examples/scripted_agent.py
"""

from pydantic import BaseModel, Field

from agent_runtime import AgentRuntime, CallTool, InMemorySink, RuntimeConfig, ToolRegistry
from agent_runtime.policy import ScriptedPolicy


class WordCount(BaseModel):
    text: str = Field(max_length=10_000)


registry = ToolRegistry()


@registry.tool("word_count", WordCount, "Count whitespace-separated words.")
def word_count(args: WordCount) -> int:
    return len(args.text.split())


sink = InMemorySink()
runtime = AgentRuntime(registry, config=RuntimeConfig(max_steps=5), sink=sink)
result = runtime.run(
    ScriptedPolicy([CallTool(tool="word_count", args={"text": "budgets make agents safe"})]),
    task="count the words",
)

print(f"state={result.state} output={result.output} steps={result.steps}")
for event in sink.events:
    print(f"  #{event.seq:<2} {event.type:<15} {event.payload}")
