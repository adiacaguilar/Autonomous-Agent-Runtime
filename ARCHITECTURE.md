# Architecture — Autonomous Agent Runtime

> Describes the implementation at **v0.4.0**. Sections marked *Planned* are not implemented.

## 1. Purpose and scope

The runtime executes a single agent run: a bounded loop in which a **policy** chooses actions
and the runtime executes them against a **tool registry**. It deliberately does **not** contain
model clients, prompt templates, memory stores or multi-agent coordination; those belong to
callers or to sibling projects.

## 2. System context

```mermaid
flowchart TB
    subgraph Host process
        App[Host application / CLI] --> RT[AgentRuntime]
        RT --> Pol[Policy implementation]
        RT --> Reg[ToolRegistry]
        Reg --> Tools[Tool handlers]
        RT --> Sink[(EventSink)]
    end
    Pol -->|ChatFn| UAP[Unified-AI-Platform<br/>model router]
    Sink -. consumed by .-> ASR[AI-Safety-Reliability-Framework<br/>evaluation]
```

## 3. Components

| Module | Responsibility | Key types |
|---|---|---|
| `lifecycle.py` | Finite-state machine; rejects illegal transitions; records timestamped history | `RunState`, `Lifecycle`, `Transition` |
| `config.py` | Immutable, validated budgets; `AGENT_RUNTIME_*` env loading with unknown-key rejection | `RuntimeConfig` |
| `tools.py` | Tool registration, name validation, argument validation, failure capture, JSON-schema export | `Tool`, `ToolRegistry`, `ToolResult` |
| `policy.py` | Action contract (discriminated union), run context, deterministic scripted policy | `CallTool`, `Finish`, `Policy`, `RunContext` |
| `runtime.py` | The run loop and its invariants | `AgentRuntime`, `RunResult`, `FailureReason`, `CancellationToken` |
| `events.py` | Event schema and sinks | `Event`, `EventSink`, `InMemorySink`, `JsonlSink` |
| `policies/llm.py` | LLM-backed policy: prompt construction, action parsing, correction retries | `LLMPolicy`, `ChatFn`, `parse_action`, `PolicyOutputError` |
| `integrations/unified_ai.py` | Adapter from a Unified-AI `Router` to `ChatFn` (lazy import) | `router_chat_fn` |
| `sandbox.py`, `_sandbox_worker.py` | Out-of-process tool execution with resource limits | `sandboxed`, `SandboxLimits`, `SandboxError` |
| `logging_config.py` | JSON-lines log formatter | `JsonFormatter`, `configure_logging` |
| `cli.py` | `agent-runtime demo | tools` | — |

Dependency direction is strictly downward: `cli → runtime → {policy, tools, lifecycle, events, config} → errors`.
No module imports `cli` or `runtime` except the package root.

## 4. Lifecycle

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> running: start
    pending --> cancelled: cancel before start
    running --> succeeded: policy returns Finish
    running --> failed: budget / tool errors / policy exception
    running --> cancelled: token set
    succeeded --> [*]
    failed --> [*]
    cancelled --> [*]
```

## 5. Data flow of one step

```mermaid
sequenceDiagram
    participant R as AgentRuntime
    participant P as Policy
    participant G as ToolRegistry
    participant T as Tool handler
    participant S as EventSink
    R->>R: check cancel / wall clock / step budget
    R->>P: decide(RunContext)
    alt Finish
        R->>S: agent.finished, run.finished
    else CallTool
        R->>S: tool.called (tool, arg_keys)
        R->>G: invoke(name, raw_args)
        G->>G: model_validate(raw_args)
        G->>T: handler(validated)
        T-->>G: output or exception
        G-->>R: ToolResult(ok, output|error)
        R->>S: tool.completed (ok, error)
        R->>R: append Observation, update error streak
    end
```

## 6. Interfaces

**Policy** (structural `Protocol`):

```python
class Policy(Protocol):
    def decide(self, context: RunContext) -> CallTool | Finish: ...
```

**Action wire format** (what an LLM-backed policy should emit; validated with `TypeAdapter(Action)`):

```json
{"kind": "call_tool", "tool": "add", "args": {"a": 1, "b": 2}}
{"kind": "finish", "output": "..."}
```

**Event schema** (one JSON object per line in `JsonlSink`):

```json
{"run_id": "…", "seq": 0, "elapsed_s": 0.0, "type": "run.started", "payload": {…}}
```

Event types: `run.started`, `tool.called`, `tool.completed`, `agent.finished`, `run.finished`.
`seq` is gap-free and starts at 0 per run; `run.finished` is always the last event.

## 7. Invariants (each covered by tests in `tests/unit/test_runtime.py`)

1. ≤ `max_steps` policy decisions per run.
2. No new step starts after `max_wall_seconds`.
3. `max_consecutive_tool_errors` consecutive failures end the run; a success resets the streak.
4. Policy exceptions → `FAILED/policy_error`; never propagated.
5. Cancellation is observed before every decision.
6. Exactly one `run.finished` event, and it is last.

## 7b. LLMPolicy decision (v0.2.0)

```mermaid
sequenceDiagram
    participant R as AgentRuntime
    participant P as LLMPolicy
    participant M as ChatFn (model)
    R->>P: decide(RunContext)
    P->>P: messages = system(tools JSON + protocol) + task + history (tool results fenced)
    loop attempt ≤ 1 + max_format_retries
        P->>M: messages
        M-->>P: reply text
        alt parses as CallTool / Finish
            P-->>R: action
        else invalid
            P->>P: append reply + correction message
        end
    end
    P-->>R: raise PolicyOutputError → FAILED/policy_error
```

Format retries are model calls *within one step*; they do not consume `max_steps`, but they do
consume wall-clock time, which is still bounded by `max_wall_seconds` between steps.

## 7c. Sandboxed tools (v0.3.0; process groups v0.4.0)

```mermaid
sequenceDiagram
    participant R as ToolRegistry
    participant H as sandboxed handler
    participant C as child: python -I _sandbox_worker.py (run by path)
    R->>H: handler(validated args)
    H->>C: spawn in a new session (minimal env), JSON on stdin
    C->>C: setrlimit CPU/AS/NOFILE/FSIZE (soft = hard)
    C->>C: import target, call fn(args dict)
    C-->>H: JSON on stdout (size-capped)
    Note over H,C: wall-clock timeout → process group killed → TimeoutError
    H->>C: on return too: SIGKILL the group (no orphaned children)
    H-->>R: output, or SandboxError / TimeoutError → ToolResult(ok=False)
```

Limits are set *before* the tool module is imported, so import-time code is constrained too, and
with soft = hard the tool can't raise them. See ADR 0003.

## 8. Security boundaries

| Boundary | Trust | Control |
|---|---|---|
| Policy output → runtime | **Untrusted** (model-generated) | Discriminated-union parsing; unknown fields rejected |
| Tool args → handler | **Untrusted** | Per-tool Pydantic model validated before the handler runs |
| Tool handler → host | **Trusted code, same process** | Optional `timeout_s` (caller stops waiting; the thread is daemonised). No sandbox; handlers run with full process privileges |
| Sandboxed tool → host | Untrusted *resource* behaviour | Separate process in its own process group; rlimits; group kill at wall-clock limit and on return; minimal env (no inherited secrets); size-capped JSON output. **No** filesystem, network or syscall isolation; a `setsid` child escapes the group kill (measured, benchmarks/B2) |
| Tool results → model | **Untrusted** (may contain injected instructions) | Fenced in `<tool_result>` and labelled untrusted in the prompt; truncated. This reduces but does not prevent indirect prompt injection; budgets limit the blast radius |
| Events / logs → storage | May be read by operators | Argument *values* are never logged — only key names |
| Environment → config | Operator-controlled | Strict validation; typos in variable names are errors |

## 9. Operational considerations

- Determinism: the clock and run-id factory are injectable, which makes every budget path testable without sleeping.
- Thread safety: one `AgentRuntime` may serve concurrent `run()` calls; per-run state is local. `JsonlSink` serialises writes with a lock (tested with 8 concurrent runs).
- Observability: JSON logs (`agent_runtime` logger) plus the event stream.

## 10. Known limitations and planned work

- *Future:* container/VM isolation for untrusted tools, async loop, run persistence/resume, native tool-calling policy, OpenTelemetry.
- Tools without `timeout_s` can overrun the wall-clock budget by their own duration.

Design decisions are recorded in [`docs/design-decisions/`](docs/design-decisions/).
