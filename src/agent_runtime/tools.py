"""Tool registry: named, typed capabilities an agent may invoke.

Arguments arriving from a policy (ultimately from a model) are untrusted. They are
validated against the tool's Pydantic model *before* the handler runs, and every
failure is converted into a ToolResult rather than propagating into the run loop.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from agent_runtime.errors import ToolNotFoundError, ToolRegistrationError

TOOL_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

# Classic TypeVar rather than PEP 695 method scopes: CodeQL mis-reports PEP 695 type
# parameters captured by closures as uninitialised locals (py/uninitialized-local-variable).
ArgsT = TypeVar("ArgsT", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class ToolResult:
    ok: bool
    output: Any = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class Tool[A: BaseModel]:
    name: str
    description: str
    args_model: type[A]
    handler: Callable[[A], Any]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool[Any]] = {}

    def register(self, tool: Tool[ArgsT]) -> Tool[ArgsT]:
        if not TOOL_NAME_PATTERN.fullmatch(tool.name):
            raise ToolRegistrationError(
                f"invalid tool name {tool.name!r}: must match {TOOL_NAME_PATTERN.pattern}"
            )
        if tool.name in self._tools:
            raise ToolRegistrationError(f"tool {tool.name!r} is already registered")
        self._tools[tool.name] = tool
        return tool

    def tool(
        self, name: str, args_model: type[ArgsT], description: str = ""
    ) -> Callable[[Callable[[ArgsT], Any]], Callable[[ArgsT], Any]]:
        """Decorator form of :meth:`register`."""

        def decorator(fn: Callable[[ArgsT], Any]) -> Callable[[ArgsT], Any]:
            self.register(Tool(name, description or (fn.__doc__ or "").strip(), args_model, fn))
            return fn

        return decorator

    def get(self, name: str) -> Tool[Any]:
        try:
            return self._tools[name]
        except KeyError:
            raise ToolNotFoundError(f"unknown tool {name!r}") from None

    def names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self) -> list[dict[str, Any]]:
        """JSON-schema descriptions suitable for presenting the toolset to a model."""
        return [
            {
                "name": t.name,
                "description": t.description,
                "parameters": t.args_model.model_json_schema(),
            }
            for t in (self._tools[n] for n in self.names())
        ]

    def invoke(self, name: str, raw_args: Mapping[str, Any]) -> ToolResult:
        try:
            tool = self.get(name)
        except ToolNotFoundError as exc:
            return ToolResult(ok=False, error=str(exc))
        try:
            args = tool.args_model.model_validate(dict(raw_args))
        except ValidationError as exc:
            return ToolResult(ok=False, error=f"invalid arguments: {exc.error_count()} error(s)")
        try:
            return ToolResult(ok=True, output=tool.handler(args))
        except Exception as exc:  # noqa: BLE001 - tool failures are data, not crashes
            return ToolResult(ok=False, error=f"{type(exc).__name__}: {exc}")
