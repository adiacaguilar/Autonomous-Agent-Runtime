"""Command-line entry point: ``agent-runtime``."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from collections.abc import Sequence

from pydantic import BaseModel, ValidationError

from agent_runtime import __version__
from agent_runtime.config import RuntimeConfig
from agent_runtime.events import EventSink, InMemorySink, JsonlSink
from agent_runtime.logging_config import configure_logging
from agent_runtime.policy import CallTool, Finish, ScriptedPolicy
from agent_runtime.runtime import AgentRuntime
from agent_runtime.tools import ToolRegistry


class _Numbers(BaseModel):
    a: float
    b: float


def demo_registry() -> ToolRegistry:
    registry = ToolRegistry()

    @registry.tool("add", _Numbers, "Return a + b.")
    def add(args: _Numbers) -> float:
        return args.a + args.b

    @registry.tool("multiply", _Numbers, "Return a * b.")
    def multiply(args: _Numbers) -> float:
        return args.a * args.b

    return registry


def _demo(args: argparse.Namespace) -> int:
    try:
        config = RuntimeConfig.from_env()
    except ValidationError as exc:
        print(f"invalid configuration: {exc}", file=sys.stderr)
        return 2
    sink: EventSink = JsonlSink(args.events) if args.events else InMemorySink()
    runtime = AgentRuntime(demo_registry(), config=config, sink=sink)
    policy = ScriptedPolicy(
        [
            CallTool(tool="add", args={"a": 2, "b": 3}),
            CallTool(tool="multiply", args={"a": 5, "b": 4}),
            Finish(output="(2 + 3) * 4 = 20"),
        ]
    )
    result = runtime.run(policy, task="compute (2 + 3) * 4")
    print(
        json.dumps(
            {
                "run_id": result.run_id,
                "state": result.state.value,
                "steps": result.steps,
                "output": result.output,
                "failure": result.failure.value if result.failure else None,
            }
        )
    )
    return 0 if result.succeeded else 1


def _tools(_: argparse.Namespace) -> int:
    print(json.dumps(demo_registry().describe(), indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-runtime", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--log-level", default="WARNING")
    sub = parser.add_subparsers(dest="command", required=True)
    demo = sub.add_parser("demo", help="run a deterministic scripted agent")
    demo.add_argument("--events", type=pathlib.Path, help="append events to this JSONL file")
    demo.set_defaults(func=_demo)
    tools = sub.add_parser("tools", help="print the demo toolset as JSON schema")
    tools.set_defaults(func=_tools)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    configure_logging(args.log_level, sys.stderr)
    code: int = args.func(args)
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
