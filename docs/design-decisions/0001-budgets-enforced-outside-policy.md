# ADR 0001 — Enforce budgets in the runtime, not the policy

- Status: Accepted
- Date: 2026-11-30

## Context
Agent policies will be backed by language models whose behaviour cannot be fully predicted.
Any limit that depends on the policy cooperating (e.g. "the prompt tells the model to stop
after 10 steps") is not a limit.

## Decision
The run loop checks cancellation, wall-clock and step budgets **before every policy call**, and
tracks consecutive tool errors after every tool call. Policies cannot observe or modify the
budget. Policy exceptions are caught and converted into a terminal `FAILED` state.

## Consequences
- Safety properties hold for any policy, including buggy or adversarial ones, and are unit-testable with a fake clock.
- Budgets are checked between steps, so a single slow tool can overrun the wall-clock budget. Pre-emptive timeouts are a planned follow-up.
