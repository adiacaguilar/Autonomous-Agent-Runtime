"""LLMPolicy driven through a real unified_ai.Router: cross-repository contract test."""

from __future__ import annotations

from unified_ai import (
    ChatRequest,
    ChatResponse,
    ProviderUnavailableError,
    RetryPolicy,
    Router,
    Target,
)

from agent_runtime import AgentRuntime, LLMPolicy, ToolRegistry
from agent_runtime.integrations.unified_ai import router_chat_fn


class ScriptedModel:
    """A unified_ai ChatModel that fails once, then replies with scripted actions."""

    name = "scripted"

    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.requests: list[ChatRequest] = []
        self.failed_once = False

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request)
        if not self.failed_once:
            self.failed_once = True
            raise ProviderUnavailableError("cold start", provider=self.name)
        return ChatResponse(provider=self.name, model=request.model, content=self.replies.pop(0))


def test_agent_runs_through_router_with_retry(registry: ToolRegistry) -> None:
    model = ScriptedModel(
        '{"kind": "call_tool", "tool": "divide", "args": {"a": 9, "b": 3}}',
        '{"kind": "finish", "output": 3}',
    )
    router = Router(
        {"scripted": model},
        {"agent": [Target(provider="scripted", model="m-1")]},
        RetryPolicy(max_attempts=2, base_delay_s=0, max_delay_s=0),
    )
    policy = LLMPolicy(
        router_chat_fn(router, "agent", temperature=0.2, max_tokens=256), registry.describe()
    )
    result = AgentRuntime(registry).run(policy, "divide 9 by 3")

    assert result.succeeded
    assert result.output == 3
    assert result.observations[0].output == 3.0
    last = model.requests[-1]
    assert last.model == "m-1"
    assert (last.temperature, last.max_tokens) == (0.2, 256)
    assert [m.role for m in last.messages] == ["system", "user", "assistant", "user"]
