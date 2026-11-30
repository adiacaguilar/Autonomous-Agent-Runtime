# Autonomous Agent Runtime

[![CI](https://github.com/adiacaguilar/Autonomous-Agent-Runtime/actions/workflows/ci.yml/badge.svg)](https://github.com/adiacaguilar/Autonomous-Agent-Runtime/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-blue.svg)](LICENSE)

**A small, strictly-bounded execution kernel for tool-using AI agents.** It owns the parts of an
agent system that must be correct regardless of how smart the model is: lifecycle, budgets,
tool-argument validation, failure containment, cancellation and an auditable event trail.

> **Status: pre-alpha (v0.3.0).** The execution kernel, an LLM-backed policy, per-tool timeouts and
> out-of-process sandboxed tools with kernel resource limits are implemented and tested. The LLM policy
> was verified live with a local model through Unified-AI-Platform. See [Implementation status](#implementation-status).

## The engineering problem

An LLM-driven agent is a loop: *decide → act → observe → repeat*. The model is non-deterministic and
its output is untrusted, so the loop around it must guarantee properties the model cannot:

| Risk | Runtime guarantee |
|---|---|
| Runaway loops / cost blow-up | Hard step budget and wall-clock budget, enforced outside the policy |
| Malformed or malicious tool arguments | Pydantic validation *before* any tool code runs |
| A tool raises | Converted to an observation the agent can recover from, never a host crash |
| A tool keeps failing | Run ends after N consecutive tool errors |
| The policy itself raises | Run ends `FAILED/policy_error`; the host process is unaffected |
| Operator needs to stop it | Thread-safe cancellation token, honoured at every step boundary |
| "What did it do?" | Ordered, append-only event log (in-memory or JSONL), without argument values |

## Core capabilities

- **Explicit lifecycle FSM** — `pending → running → {succeeded | failed | cancelled}`; illegal transitions raise.
- **Typed tool registry** — names validated, duplicates rejected, JSON-schema export for presenting tools to a model.
- **Pluggable policies** — anything with `decide(context) -> CallTool | Finish`; actions parse from untrusted JSON via a discriminated union.
- **Budgets** — `max_steps`, `max_wall_seconds`, `max_consecutive_tool_errors`, validated and loadable from `AGENT_RUNTIME_*` env vars.
- **Event sinks** — `InMemorySink`, thread-safe `JsonlSink`; every run emits exactly one `run.finished`.
- **`LLMPolicy`**: any chat model as a policy, via a JSON action protocol that works with small local models. Invalid replies get a correction message and bounded retries; tool results are fenced as untrusted data and truncated.
- **Per-tool timeouts** (`timeout_s`), enforced from a daemon thread so a hung tool can't block the run or process exit.
- **Sandboxed tools**: `sandboxed("pkg.mod:fn", SandboxLimits(...))` runs a tool in a fresh `python -I` process under CPU, memory, open-file and file-size limits, with a minimal environment and a JSON-only channel. The process is **killed** at the wall-clock limit.
- **Unified-AI-Platform adapter**: `router_chat_fn(router, route)` turns a model router (retries, fallback, circuit breakers) into a `ChatFn`.
- **Structured JSON logging** and a small CLI.

## Implementation status

| Component | Status |
|---|---|
| Lifecycle state machine | ✅ Implemented, tested |
| Tool registry + argument validation | ✅ Implemented, tested |
| Run loop with step / wall-clock / error budgets | ✅ Implemented, tested |
| Cancellation | ✅ Implemented, tested |
| Event log (memory, JSONL) | ✅ Implemented, tested (incl. concurrent writers) |
| CLI (`demo`, `tools`) | ✅ Implemented, e2e-tested |
| LLM-backed policy (`LLMPolicy`) | ✅ Implemented, tested, verified live (see below) |
| Unified-AI-Platform integration | ✅ Implemented; cross-repo contract test against a real `Router` |
| Per-tool timeouts (caller stops waiting) | ✅ Implemented, tested |
| Out-of-process sandboxed tools (kill on timeout, rlimits) | ✅ Implemented, tested with real processes (memory limit on Linux) |
| Async run loop, persistence & resume | ⏳ Planned |

## Architecture

```mermaid
flowchart LR
    Caller -->|run(policy, task)| RT[AgentRuntime]
    RT -->|decide(ctx)| P[Policy]
    P -->|CallTool / Finish| RT
    RT -->|invoke(name, raw_args)| TR[ToolRegistry]
    TR -->|validate| M[Pydantic args model]
    TR -->|handler(args)| T[Tool]
    RT --> LC[Lifecycle FSM]
    RT -->|Event| S[(EventSink)]
```

Full design, data flow, interfaces and security boundaries: **[ARCHITECTURE.md](ARCHITECTURE.md)**.

## Technology stack

Python 3.12+ · Pydantic v2 (validation) · stdlib only otherwise (Unified-AI-Platform optional) · uv · Ruff · mypy (strict) · pytest · GitHub Actions · CodeQL

## Installation

```bash
git clone https://github.com/adiacaguilar/Autonomous-Agent-Runtime.git
cd Autonomous-Agent-Runtime
uv sync
```

## Quick start

```bash
uv run agent-runtime demo --events runs/demo.jsonl
# {"run_id": "...", "state": "succeeded", "steps": 3, "output": "(2 + 3) * 4 = 20", "failure": null}

AGENT_RUNTIME_MAX_STEPS=1 uv run agent-runtime demo     # budget enforcement → exit 1
uv run agent-runtime tools                               # toolset as JSON schema
```

## Runnable example

```python
from pydantic import BaseModel, Field
from agent_runtime import AgentRuntime, CallTool, RuntimeConfig, ScriptedPolicy, ToolRegistry


class WordCount(BaseModel):
    text: str = Field(max_length=10_000)


registry = ToolRegistry()


@registry.tool("word_count", WordCount, "Count whitespace-separated words.")
def word_count(args: WordCount) -> int:
    return len(args.text.split())


runtime = AgentRuntime(registry, config=RuntimeConfig(max_steps=5))
result = runtime.run(
    ScriptedPolicy([CallTool(tool="word_count", args={"text": "budgets make agents safe"})]),
    task="count",
)
assert result.succeeded and result.output == 4
```

`uv run python examples/scripted_agent.py` runs this and prints the event trail.

### Sandboxed tools

`uv run python examples/sandboxed_agent.py`:

```text
step 1: word_stats -> {'words': 8, 'unique': 7}
step 2: runaway -> TimeoutError: sandboxed tool killed after 1.0s
state=succeeded in 1.1s; runaway tool killed, run continued
```

The sandbox is a *resource* boundary, not a security boundary against hostile native code: there is
no filesystem, network or syscall isolation. Use containers or VMs for untrusted code.

### A real LLM agent

`examples/llm_agent_live.py` connects `LLMPolicy` to a local model through Unified-AI-Platform and
gives it a population-lookup tool and a calculator. Actual run on 2026-11-30 (LM Studio,
`qwen3.6-35b-a3b-mlx`):

```text
step 1: population({'city': 'gothenburg'}) -> 610000
step 2: population({'city': 'malmo'}) -> 360000
step 3: population({'city': 'stockholm'}) -> 990000
step 4: calculator({'expression': '(610000 + 360000) / 990000 * 100'}) -> 97.97979797979798

state=succeeded steps=5 output=98.0
model calls=5 format errors=0
```

This is a single run on one model, shown to demonstrate the integration. It is not a benchmark.

## Testing

```bash
uv run pytest --cov            # unit + integration + e2e, branch coverage (CI gate: 90%)
uv run pytest tests/unit       # fast, isolated
```

Tests cover budget enforcement, failure containment, cancellation races at step boundaries,
concurrent JSONL writers, rejection of malformed actions/arguments, and the CLI as a subprocess.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md). All gates run in CI on Python 3.12 and 3.13:
`ruff format --check`, `ruff check`, `mypy --strict`, `pytest --cov`, wheel build + smoke test,
`pip-audit`, dependency review and CodeQL.

## Roadmap

See [ROADMAP.md](ROADMAP.md).

## Known limitations

- Without `timeout_s`, a slow tool can overrun the wall-clock budget by its own duration. With it, the runtime stops waiting, but the tool's thread keeps running in the background (Python can't kill threads).
- In-process tools run with the runtime's privileges. Sandboxed tools add resource limits and pre-emption, but no filesystem or network isolation. POSIX only, and macOS does not enforce the memory limit.
- No persistence: a run cannot be resumed after process exit.
- `LLMPolicy` re-sends the full history each step (no summarisation), so long runs grow the prompt linearly.

## Part of a portfolio

One of five independently usable projects; see the portfolio map in the
[profile README](https://github.com/adiacaguilar). This runtime executes agents; models come from
**Unified-AI-Platform**, evaluation from **AI-Safety-Reliability-Framework**.

## Contributing & license

Contributions welcome — read [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).
Licensed under the [Apache License 2.0](LICENSE).
