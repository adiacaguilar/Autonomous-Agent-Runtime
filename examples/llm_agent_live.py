"""A real LLM agent: Unified-AI-Platform routes to a local model, this runtime enforces budgets.

    uv run python examples/llm_agent_live.py [model]

Needs an OpenAI-compatible server on 127.0.0.1:1234 (e.g. LM Studio) and the
unified-ai-platform package (installed by `uv sync` as a dev dependency). Not run in CI.
"""

import ast
import operator
import sys
from collections.abc import Callable

from pydantic import BaseModel, Field
from unified_ai import OpenAICompatibleProvider, RetryPolicy, Router, Target

from agent_runtime import AgentRuntime, InMemorySink, LLMPolicy, RuntimeConfig, ToolRegistry
from agent_runtime.integrations.unified_ai import router_chat_fn

MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen3.6-35b-a3b-mlx"
POPULATION = {"gothenburg": 610_000, "stockholm": 990_000, "malmo": 360_000}
_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


class Expr(BaseModel):
    expression: str = Field(max_length=200, description="Arithmetic using + - * / and numbers")


class City(BaseModel):
    city: str = Field(max_length=50)


def _eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.left), _eval(node.right))
    raise ValueError("only numbers and + - * / are allowed")


registry = ToolRegistry()


@registry.tool("population", City, "Population of a Swedish city (lowercase, ASCII name).")
def population(args: City) -> int:
    return POPULATION[args.city.lower()]


@registry.tool("calculator", Expr, "Evaluate an arithmetic expression.", timeout_s=2.0)
def calculator(args: Expr) -> float:
    return _eval(ast.parse(args.expression, mode="eval"))


router = Router(
    {"local": OpenAICompatibleProvider("local", "http://127.0.0.1:1234/v1", timeout_s=300)},
    {"agent": [Target(provider="local", model=MODEL)]},
    RetryPolicy(max_attempts=2, base_delay_s=0.5, max_delay_s=2.0),
)
policy = LLMPolicy(router_chat_fn(router, "agent", max_tokens=4096), registry.describe())
sink = InMemorySink()
runtime = AgentRuntime(registry, RuntimeConfig(max_steps=8, max_wall_seconds=600), sink=sink)

result = runtime.run(
    policy,
    "What is the combined population of Gothenburg and Malmo, as a percentage of "
    "Stockholm's population? Round to one decimal place.",
)
for o in result.observations:
    print(f"step {o.step}: {o.action.tool}({o.action.args}) -> {o.output if o.ok else o.error}")
print(f"\nstate={result.state} steps={result.steps} output={result.output!r}")
print(f"model calls={policy.model_calls} format errors={policy.format_errors}")
