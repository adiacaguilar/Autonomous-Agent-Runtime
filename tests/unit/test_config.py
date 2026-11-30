import pytest
from pydantic import ValidationError

from agent_runtime import RuntimeConfig


def test_defaults_are_bounded() -> None:
    cfg = RuntimeConfig()
    assert cfg.max_steps == 32
    assert cfg.max_wall_seconds == 300.0


def test_from_env_reads_prefixed_variables_only() -> None:
    cfg = RuntimeConfig.from_env(
        {"AGENT_RUNTIME_MAX_STEPS": "5", "AGENT_RUNTIME_MAX_WALL_SECONDS": "1.5", "HOME": "/x"}
    )
    assert (cfg.max_steps, cfg.max_wall_seconds) == (5, 1.5)


@pytest.mark.parametrize(
    "env",
    [
        {"AGENT_RUNTIME_MAX_STEPS": "0"},
        {"AGENT_RUNTIME_MAX_STEPS": "many"},
        {"AGENT_RUNTIME_MAX_WALL_SECONDS": "-1"},
        {"AGENT_RUNTIME_MAX_STEP": "5"},  # typo must not be silently ignored
    ],
)
def test_from_env_rejects_invalid_values(env: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        RuntimeConfig.from_env(env)


def test_config_is_immutable() -> None:
    cfg = RuntimeConfig()
    with pytest.raises(ValidationError):
        cfg.max_steps = 99  # type: ignore[misc]
