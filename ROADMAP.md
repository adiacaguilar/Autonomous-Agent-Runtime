# Roadmap

Status legend: ✅ done · 🔜 next · ⏳ later. Items move only when implemented *and* tested.

## Phase 1 — Engineering foundation ✅
- ✅ Lifecycle FSM, typed tool registry, budgeted run loop, cancellation, event log, CLI
- ✅ CI: format, lint, strict typing, tests (3.12/3.13), build smoke test, pip-audit, dependency review, CodeQL
- ✅ Architecture documentation and ADRs

## Phase 2 — Real agents 🔜
- LLM-backed policy adapter consuming the Unified-AI-Platform `ChatModel` contract
- Pre-emptive per-tool timeouts
- Run persistence and resume from the event log

## Phase 3 — Isolation and scale ⏳
- Out-of-process tool execution with resource limits
- Async run loop; concurrent tool calls where safe
- OpenTelemetry trace export
