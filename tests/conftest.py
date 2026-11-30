from __future__ import annotations

import itertools

import pytest
from pydantic import BaseModel

from agent_runtime import ToolRegistry


class FakeClock:
    """Monotonic clock that only advances when told to."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class Numbers(BaseModel):
    a: float
    b: float


class Empty(BaseModel):
    pass


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def ids() -> itertools.count[int]:
    return itertools.count()


@pytest.fixture
def registry() -> ToolRegistry:
    reg = ToolRegistry()

    @reg.tool("add", Numbers, "Return a + b.")
    def add(args: Numbers) -> float:
        return args.a + args.b

    @reg.tool("divide", Numbers)
    def divide(args: Numbers) -> float:
        """Return a / b."""
        return args.a / args.b

    @reg.tool("boom", Empty)
    def boom(_: Empty) -> None:
        raise RuntimeError("tool exploded")

    return reg
