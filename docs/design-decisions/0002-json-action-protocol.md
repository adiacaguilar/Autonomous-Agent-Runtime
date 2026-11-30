# ADR 0002 — LLMPolicy uses a JSON action protocol, not native tool calling

- Status: Accepted
- Date: 2026-11-30

## Context
The policy must work with hosted APIs and small local models alike, and the runtime must not
depend on any model SDK.

## Decision
`LLMPolicy` asks the model for exactly one JSON object matching the runtime's `Action` union and
parses it with the same validator the runtime uses. Invalid replies get a correction message and up
to `max_format_retries` retries. The model is reached through a plain `ChatFn` callable.

## Alternatives considered
- **Native function calling** (OpenAI `tools`): more robust on models that support it, but support
  varies by model and server. Unified-AI-Platform v0.2.0 now exposes tool calling, so a native-calling
  policy is a natural Phase 3 addition alongside this one.
- **Depend on Unified-AI-Platform directly**: couples releases; the duck-typed adapter in
  `integrations/unified_ai.py` gives the same convenience without a hard dependency.

## Consequences
Works with any chat model (verified live with a local Qwen model: 5 calls, 0 format errors on a
4-tool-call task). Costs some prompt tokens for the protocol description; correction retries cost
extra model calls, which are counted in `model_calls` / `format_errors`.
