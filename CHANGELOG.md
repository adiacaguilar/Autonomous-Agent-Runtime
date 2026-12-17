# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). SemVer; pre-1.0 minor versions may break APIs.

## [0.4.0] - 2026-12-17
### Added
- `benchmarks/`: B1 differential fault injection (10,000 runs, 10 invariants, 11 mutants),
  B2 sandbox containment (11 misbehaviours, real processes), B3 per-step overhead. Results are
  committed and CI fails if B1/B2 drift.
- Terminal demo (`demo/demo.sh`, `demo/demo.cast`, `demo/demo.svg`).
### Fixed
- Sandboxed tools: processes started by a tool no longer outlive it. The tool runs in its own
  process group, which is killed on timeout and after the tool returns. Found by B2.
### Changed
- Sandboxed tools: the worker runs by file path instead of `-m agent_runtime._sandbox_worker`,
  so the child no longer imports pydantic. Round trip p50 162 ms → 32 ms (B2).

## [0.3.0] - 2026-11-30
### Added
- `agent_runtime.sandbox`: `sandboxed`, `SandboxLimits`, `SandboxError`.
- `examples/sandboxed_agent.py`.
### Development
- `unified-ai-platform` dev dependency pinned to the `v0.2.0` release tag.

## [0.2.0] - 2026-11-30
### Added
- `LLMPolicy`, `ChatFn`, `parse_action`, `PolicyOutputError` (`agent_runtime.policies`).
- `agent_runtime.integrations.unified_ai.router_chat_fn`.
- Per-tool `timeout_s` on `Tool` and `ToolRegistry.tool(...)`.
- `examples/llm_agent_live.py`.
### Changed
- Test runs treat warnings as errors.
### Development
- Dev dependency on `unified-ai-platform`, pinned by commit (switch to the `v0.2.0` tag once that release exists).

## [0.1.0] - 2026-11-30
### Added
- Lifecycle FSM, typed tool registry, budgeted run loop, cancellation, event log, CLI.
