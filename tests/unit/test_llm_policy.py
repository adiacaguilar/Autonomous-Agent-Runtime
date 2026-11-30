from __future__ import annotations

import json
from collections.abc import Sequence

import pytest
from pydantic import ValidationError

from agent_runtime import (
    AgentRuntime,
    CallTool,
    FailureReason,
    Finish,
    LLMPolicy,
    Observation,
    PolicyOutputError,
    RunContext,
    ToolRegistry,
    parse_action,
)
from agent_runtime.policies.llm import ChatMessage


class ScriptedChat:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.calls: list[list[ChatMessage]] = []

    def __call__(self, messages: Sequence[ChatMessage]) -> str:
        self.calls.append(list(messages))
        return self.replies.pop(0)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"kind": "finish", "output": 3}', Finish(output=3)),
        ('```json\n{"kind": "finish", "output": "a"}\n```', Finish(output="a")),
        ('Sure! Here you go: {"kind": "finish", "output": 1} hope that helps', Finish(output=1)),
        (
            '{"kind": "call_tool", "tool": "add", "args": {"a": 1, "b": {"c": 2}}}',
            CallTool(tool="add", args={"a": 1, "b": {"c": 2}}),
        ),
        (
            '{"kind": "finish", "output": "brace } and \\" quote {"}',
            Finish(output='brace } and " quote {'),
        ),
    ],
)
def test_parse_action_tolerates_real_model_formatting(text: str, expected: object) -> None:
    assert parse_action(text) == expected


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("I think the answer is 4.", ValueError),
        ('{"kind": "finish"', ValueError),
        ('{"kind": "explode"}', ValidationError),
        ('{"kind": "call_tool", "tool": "x", "args": {}, "sudo": true}', ValidationError),
    ],
)
def test_parse_action_rejects_invalid_replies(text: str, error: type[Exception]) -> None:
    with pytest.raises(error):
        parse_action(text)


def test_messages_include_tools_task_and_fenced_history(registry: ToolRegistry) -> None:
    policy = LLMPolicy(ScriptedChat(), registry.describe(), extra_instructions="Be terse.")
    ctx = RunContext(run_id="r", task="add things")
    ctx.observations.append(
        Observation(1, CallTool(tool="add", args={"a": 1, "b": 2}), ok=True, output=3.0)
    )
    ctx.observations.append(
        Observation(2, CallTool(tool="boom"), ok=False, error="RuntimeError: x")
    )
    msgs = policy.messages(ctx)
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user", "assistant", "user"]
    assert '"name": "add"' in msgs[0]["content"]
    assert msgs[0]["content"].endswith("Be terse.")
    assert msgs[1]["content"] == "Task: add things"
    assert json.loads(msgs[2]["content"])["tool"] == "add"
    assert "<tool_result>\n" + json.dumps({"ok": True, "output": 3.0}) in msgs[3]["content"]
    assert "untrusted data" in msgs[3]["content"]
    assert '"error": "RuntimeError: x"' in msgs[5]["content"]


def test_long_observations_are_truncated(registry: ToolRegistry) -> None:
    policy = LLMPolicy(ScriptedChat(), registry.describe(), max_observation_chars=50)
    ctx = RunContext(run_id="r", task="t")
    ctx.observations.append(Observation(1, CallTool(tool="add"), ok=True, output="x" * 500))
    content = policy.messages(ctx)[-1]["content"]
    assert "…[truncated]" in content
    assert len(content) < 200


def test_invalid_reply_gets_a_correction_and_a_retry(registry: ToolRegistry) -> None:
    chat = ScriptedChat("The answer is 3", '{"kind": "finish", "output": 3}')
    policy = LLMPolicy(chat, registry.describe())
    assert policy.decide(RunContext(run_id="r", task="t")) == Finish(output=3)
    assert (policy.model_calls, policy.format_errors) == (2, 1)
    retry_msgs = chat.calls[1]
    assert retry_msgs[-2] == {"role": "assistant", "content": "The answer is 3"}
    assert "not a valid action (ValueError)" in retry_msgs[-1]["content"]


def test_exhausted_retries_raise_and_fail_the_run_cleanly(registry: ToolRegistry) -> None:
    policy = LLMPolicy(
        ScriptedChat("nope", "still nope"), registry.describe(), max_format_retries=1
    )
    result = AgentRuntime(registry).run(policy, "t")
    assert result.failure is FailureReason.POLICY_ERROR
    assert result.detail is not None
    assert result.detail.startswith("PolicyOutputError: model produced no valid action after 2")


def test_policy_output_error_is_a_runtime_error() -> None:
    with pytest.raises(PolicyOutputError):
        LLMPolicy(ScriptedChat("x"), [], max_format_retries=0).decide(RunContext("r", "t"))
    with pytest.raises(ValueError, match="max_format_retries"):
        LLMPolicy(ScriptedChat(), [], max_format_retries=-1)


def test_full_run_with_scripted_model(registry: ToolRegistry) -> None:
    chat = ScriptedChat(
        '{"kind": "call_tool", "tool": "add", "args": {"a": 2, "b": 3}}',
        '```json\n{"kind": "finish", "output": "five"}\n```',
    )
    result = AgentRuntime(registry).run(LLMPolicy(chat, registry.describe()), "add 2 and 3")
    assert result.succeeded
    assert result.output == "five"
    assert result.observations[0].output == 5.0
