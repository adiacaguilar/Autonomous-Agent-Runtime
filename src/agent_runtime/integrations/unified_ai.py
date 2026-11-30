"""Adapter: use a Unified-AI-Platform ``Router`` (or any ``ChatModel``) as an LLMPolicy ``ChatFn``.

Requires ``unified-ai-platform`` to be installed; it is not a dependency of this package.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from agent_runtime.policies.llm import ChatFn, ChatMessage


def router_chat_fn(
    router: Any,
    route: str,
    *,
    temperature: float | None = 0.0,
    max_tokens: int | None = None,
) -> ChatFn:
    """Return a ChatFn that sends messages through ``router.complete`` on ``route``."""
    from unified_ai import ChatRequest, Message  # noqa: PLC0415 - optional dependency

    def chat(messages: Sequence[ChatMessage]) -> str:
        request = ChatRequest(
            model=route,
            messages=tuple(Message(role=m["role"], content=m["content"]) for m in messages),
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return str(router.complete(request).response.content)

    return chat
