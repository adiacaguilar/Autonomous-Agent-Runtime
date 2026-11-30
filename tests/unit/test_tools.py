import pytest
from pydantic import BaseModel

from agent_runtime import Tool, ToolNotFoundError, ToolRegistrationError, ToolRegistry
from tests.conftest import Numbers


def test_invoke_validates_and_runs(registry: ToolRegistry) -> None:
    result = registry.invoke("add", {"a": 2, "b": "3"})
    assert result.ok
    assert result.output == 5.0


def test_invalid_arguments_never_reach_handler() -> None:
    calls: list[Numbers] = []
    reg = ToolRegistry()
    reg.register(Tool("record", "", Numbers, calls.append))
    result = reg.invoke("record", {"a": "not-a-number"})
    assert not result.ok
    assert result.error is not None
    assert result.error.startswith("invalid arguments: 2 error(s)")
    assert calls == []


def test_handler_exception_becomes_error_result(registry: ToolRegistry) -> None:
    result = registry.invoke("boom", {})
    assert result == type(result)(ok=False, error="RuntimeError: tool exploded")


def test_unknown_tool_is_an_error_result_not_an_exception(registry: ToolRegistry) -> None:
    result = registry.invoke("nope", {})
    assert not result.ok
    assert "unknown tool 'nope'" in (result.error or "")
    with pytest.raises(ToolNotFoundError):
        registry.get("nope")


@pytest.mark.parametrize("name", ["", "Add", "1add", "add-numbers", "a" * 65, "add numbers"])
def test_rejects_invalid_names(name: str) -> None:
    with pytest.raises(ToolRegistrationError, match="invalid tool name"):
        ToolRegistry().register(Tool(name, "", Numbers, lambda _: None))


def test_rejects_duplicate_names(registry: ToolRegistry) -> None:
    with pytest.raises(ToolRegistrationError, match="already registered"):
        registry.register(Tool("add", "", Numbers, lambda _: None))


def test_describe_exposes_sorted_json_schemas(registry: ToolRegistry) -> None:
    described = registry.describe()
    assert [d["name"] for d in described] == ["add", "boom", "divide"]
    add = described[0]
    assert add["description"] == "Return a + b."
    assert set(add["parameters"]["required"]) == {"a", "b"}
    # docstring is used when no explicit description is given
    assert described[2]["description"] == "Return a / b."


def test_extra_fields_follow_model_config() -> None:
    class Strict(BaseModel, extra="forbid"):
        x: int

    reg = ToolRegistry()
    reg.register(Tool("strict", "", Strict, lambda a: a.x))
    assert not reg.invoke("strict", {"x": 1, "injected": True}).ok
    assert reg.invoke("strict", {"x": 1}).output == 1
