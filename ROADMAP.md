# Roadmap

Status legend: ✅ done · 🔜 next · ⏳ later. Items move only when implemented *and* tested.

## Phase 1 — Engineering foundation ✅
- ✅ Lifecycle FSM, typed tool registry, budgeted run loop, cancellation, event log, CLI
- ✅ CI: format, lint, strict typing, tests (3.12/3.13), build smoke test, pip-audit, dependency review, CodeQL
- ✅ Architecture documentation and ADRs

## Phase 2 — Real agents ✅ (v0.2.0)
- ✅ `LLMPolicy` with a JSON action protocol, correction retries and untrusted-output fencing
- ✅ Unified-AI-Platform adapter; cross-repo contract test; verified live with a local model
- ✅ Per-tool timeouts

## Phase 3 — Isolation ✅ (v0.3.0)
- ✅ Out-of-process tool execution with CPU/memory/file limits and kill-on-timeout (true pre-emption)

## Phase 4 — Evidence ✅ (v0.4.0)
- ✅ Fault-injection benchmark against a reference model, with a mutation check (B1)
- ✅ Sandbox containment benchmark with real processes (B2); fixed orphaned child processes
- ✅ Per-step overhead (B3); CI fails if B1/B2 results drift

## Future (unscheduled)
- Container/VM isolation for untrusted tools
- Run persistence and replay from the event log
- Native tool-calling policy (Unified-AI-Platform `ToolSpec`)
- Async run loop; OpenTelemetry trace export
