# ADR 0003 — Out-of-process tools with self-applied rlimits

- Status: Accepted
- Date: 2026-11-30

## Context
Thread-based `timeout_s` (v0.2.0) stops *waiting* but cannot stop a tool: a runaway handler keeps
burning CPU, memory or disk for the life of the process.

## Decision
`sandboxed(target, limits)` runs each call in a fresh `python -I` child that applies `RLIMIT_CPU`,
`RLIMIT_AS`, `RLIMIT_NOFILE` and `RLIMIT_FSIZE` to itself (soft = hard) before importing the tool. The
parent enforces the wall-clock limit by killing the child, passes a minimal environment, and accepts
only a size-capped JSON result. The target is referenced as `module:function` rather than a pickled
callable, so nothing executable crosses the process boundary.

## Alternatives considered
- **`preexec_fn` in the parent**: unsafe with threads (CPython docs) and harder to test.
- **`multiprocessing` with pickled callables**: lets closures and arbitrary objects cross the boundary; the spawn cost is similar.
- **Containers / seccomp**: real security isolation, but a heavyweight dependency for a library. It's the right next layer for hostile code.

## Consequences
True pre-emption and resource containment, at roughly one interpreter start per call (tens of ms).
macOS does not enforce `RLIMIT_AS`, so the memory-limit test runs on Linux CI only.
