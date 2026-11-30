"""Runtime configuration: validated, immutable, loadable from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Self

from pydantic import BaseModel, ConfigDict, Field

ENV_PREFIX = "AGENT_RUNTIME_"


class RuntimeConfig(BaseModel):
    """Execution budgets for a single run.

    Budgets are the primary safety mechanism of the runtime: an agent can never execute
    more than ``max_steps`` actions or run longer than ``max_wall_seconds``, regardless
    of what its policy decides.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_steps: int = Field(default=32, ge=1, le=10_000)
    max_wall_seconds: float = Field(default=300.0, gt=0, le=86_400)
    max_consecutive_tool_errors: int = Field(default=3, ge=1, le=100)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Self:
        """Build a config from ``AGENT_RUNTIME_*`` variables; unknown keys are rejected."""
        env = os.environ if environ is None else environ
        values = {
            key.removeprefix(ENV_PREFIX).lower(): value
            for key, value in env.items()
            if key.startswith(ENV_PREFIX)
        }
        return cls.model_validate(values)
