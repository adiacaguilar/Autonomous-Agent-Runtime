import pytest
from pydantic import TypeAdapter, ValidationError

from agent_runtime import Action, CallTool, Finish, Observation, RunContext, ScriptedPolicy

ACTION = TypeAdapter(Action)


def test_actions_parse_from_untrusted_json() -> None:
    assert ACTION.validate_json('{"kind":"finish","output":42}') == Finish(output=42)
    parsed = ACTION.validate_python({"kind": "call_tool", "tool": "add", "args": {"a": 1}})
    assert parsed == CallTool(tool="add", args={"a": 1})


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "explode"},
        {"kind": "call_tool"},
        {"kind": "call_tool", "tool": ""},
        {"kind": "finish", "output": 1, "sudo": True},
    ],
)
def test_malformed_actions_are_rejected(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ACTION.validate_python(payload)


def test_scripted_policy_replays_then_finishes_with_last_output() -> None:
    call = CallTool(tool="add", args={"a": 1, "b": 2})
    policy = ScriptedPolicy([call])
    ctx = RunContext(run_id="r", task="t")
    assert policy.decide(ctx) is call
    ctx.observations.append(Observation(step=1, action=call, ok=True, output=3.0))
    assert policy.decide(ctx) == Finish(output=3.0)


def test_scripted_policy_with_no_actions_finishes_empty() -> None:
    assert ScriptedPolicy([]).decide(RunContext(run_id="r", task="t")) == Finish(output=None)
