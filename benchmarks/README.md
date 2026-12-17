# Measured results

Three studies of the claims this runtime makes. Every number below comes from a script in this
folder. Deterministic outputs are in [`results/`](results/), and CI re-runs B1 and B2 on every pull
request and fails if they change. Timings depend on the machine, so they go to
[`results/timing/`](results/timing/) and CI checks them only against generous ceilings.

```bash
uv run python benchmarks/b1_fault_injection.py       # ~10 s, deterministic
uv run python benchmarks/b2_sandbox_containment.py   # ~45 s, real processes, Linux only
uv run python benchmarks/b3_step_overhead.py         # ~5 s, timing only
```

Committed timings were measured on a Linux x86_64 container with Python 3.12.

## B1. Do the guarantees hold under adversarial policies and faulty tools?

**Method.** Differential fault injection. A seeded generator builds 10,000 runs, each with
random budgets (`max_steps` 1–12, `max_consecutive_tool_errors` 1–4, wall clock 10 s, 30 s or
1,000 s) and a random script of up to 15 moves. Most moves are faults: tools that raise,
unknown tool names, wrong-type, missing, oversized or injected argument keys, a policy that
raises, cancellation mid-run, and tools that use up (virtual) wall-clock time. Each run executes
on the real `AgentRuntime` with a fake clock. A separate reference model of about 40 lines,
written without reference to `runtime.py`, predicts the outcome. Every run is checked against
ten invariants:

| invariant | checks |
|---|---|
| `no_exception_escapes` | `run()` returns a result whatever the policy or tools do |
| `state_matches_reference`, `failure_reason_matches_reference`, `steps_match_reference` | outcome equals the reference model's |
| `events_match_reference` | the exact event-type sequence equals the reference model's |
| `steps_within_budget` | steps ≤ `max_steps` |
| `single_terminal_event` | `seq` is 0..n−1; `run.finished` occurs exactly once, last |
| `invalid_args_never_reach_tool` | no handler receives arguments that fail validation |
| `arg_values_never_logged` | a canary planted in argument values never appears in an event |
| `observations_match_tool_calls` | one observation per tool call, with the right `ok` flag |

**Workload.** 23,507 policy decisions, 19,969 tool calls, 34,717 scripted fault moves. Outcomes
cover every terminal path: 3,538 succeeded, 2,140 too many tool errors, 1,570 step budget,
1,150 cancelled, 867 policy error, 735 wall clock.

**Result: 0 of 10,000 runs violated any invariant.**

**Is the check capable of failing?** A clean result means little if the harness can't detect a
broken runtime. So it is re-run against 11 *mutants*: copies of the runtime with one plausible
bug each, applied as source patches at load time.

| mutant | bug | runs that caught it | caught by |
|---|---|---|---|
| `step_budget_off_by_one` | allows `max_steps` + 1 decisions | 1,570 | budget, reference |
| `error_streak_not_reset` | a success doesn't reset the error count | 530 | reference |
| `error_budget_off_by_one` | allows one extra failed call | 2,140 | reference |
| `wall_clock_unchecked` | wall-clock budget never enforced | 735 | reference |
| `cancel_ignored_mid_run` | cancellation only checked before step 1 | 951 | reference |
| `policy_errors_escape` | a raising policy crashes the caller | 867 | no exception escapes |
| `arg_values_logged` | `tool.called` events include argument values | 7,452 | canary |
| `finish_event_skipped` | successful runs emit no `run.finished` | 3,538 | single terminal event |
| `validation_skipped` | tool arguments aren't validated | 3,457 | handler check, reference |
| `tool_errors_escape` | a raising tool crashes the run | 2,082 | no exception escapes |
| `unknown_tool_escapes` | an unknown tool name raises | 1,523 | no exception escapes |

**11 of 11 mutants killed.** The script fails loudly if a mutant's target text no longer exists
in the source, so the mutants can't silently stop applying as the code changes.

**Limits of this evidence.** The fault model, the reference model and the mutants were written
by the same author as the runtime. A misunderstanding shared by both models would not show up,
and the mutants are the bugs the author thought of, not a random sample. The tools are
synchronous and in-process, and time is virtual, so B1 says nothing about real-time behaviour or
threads (`timeout_s`). Error messages from tools and policies are logged as they are. A tool
that puts an argument value into its exception message will put it in the log, and B1 doesn't
test that case.

## B2. Does the process sandbox contain misbehaving tools?

**Method.** Eleven misbehaving tools, each run 10 times through `ToolRegistry.invoke` with a
`sandboxed` handler in a real child process. A trial counts as *contained* when the host gets a
failed `ToolResult` (for the secret case, a result without the secret) and no process the tool
started is still alive 2 s later.

| case | misbehaviour | contained |
|---|---|---|
| `busy_loop` | infinite CPU loop, 0.5 s wall-clock limit | 10/10 |
| `blocking_sleep` | sleeps for an hour, 0.5 s wall-clock limit | 10/10 |
| `cpu_limit` | infinite CPU loop, 1 CPU-second rlimit | 10/10 |
| `memory_bomb` | allocates 2 GiB under a 256 MiB limit | 10/10 |
| `disk_fill` | writes 50 MiB under a 1 MiB file-size limit | 10/10 |
| `fd_exhaustion` | opens 10,000 files under a 64-descriptor limit | 10/10 |
| `oversized_output` | returns 3 MB against a 1 MiB cap | 10/10 |
| `secret_in_env` | reads the environment; host has a fake API key set | 10/10 |
| `orphan_after_timeout` | starts a child, then hangs until killed | 10/10 |
| `orphan_after_return` | starts a background child, then returns | 10/10 |
| `setsid_escape` | starts a child in a **new session**, then returns | **0/10 (known gap)** |

**This benchmark found a real bug.** On v0.3.0 both orphan cases were **0/10**: killing the tool
process left its children running, still consuming resources, after the host had been told the
tool was stopped. v0.4.0 starts each tool in its own process group and kills the whole group on
return and on timeout. `setsid_escape` stays in the table on purpose: a process that leaves the
group can't be reached by a group kill. Only a container or cgroup can contain it.

**Timing** ([`results/timing/b2_sandbox_containment.json`](results/timing/b2_sandbox_containment.json)):

| measure | value |
|---|---|
| wall-clock kill, time past the limit | p50 2 ms, max 3 ms |
| CPU-limit kill, wall time past 1 CPU-second | p50 8 ms, max 24 ms |
| sandboxed call round trip (`add`, 50 calls) | p50 32 ms, p95 36 ms |

Measuring round-trip cost surfaced a second problem. The child imported the whole
`agent_runtime` package, and with it pydantic, on every call. v0.3.0 measured **p50 162 ms**.
v0.4.0 runs the stdlib-only worker by file path and measures **p50 32 ms, about 5x faster**.
To reproduce the v0.3.0 figures, run B2 after `git checkout v0.3.0 -- src/agent_runtime/sandbox.py`.

**Limits of this evidence.** Linux only (macOS doesn't enforce `RLIMIT_AS`). Ten trials per case
show that the mechanism works, not a failure rate: zero failures in 10 trials still allows a
true failure rate up to about 26% (95% one-sided). The sandbox is a *resource* boundary. It has
no filesystem, network or syscall isolation, and B2 doesn't test those because they aren't
claimed. Output over the cap is rejected, but it is read into host memory first.

## B3. What does the kernel cost per step?

A policy calls a no-op tool for 5,000 steps. Median of 5 repeats
([`results/timing/b3_step_overhead.json`](results/timing/b3_step_overhead.json)):

| | µs per step |
|---|---|
| building the args model and calling the handler directly | 0.5 |
| `AgentRuntime`, `InMemorySink` | 16.5 |
| `AgentRuntime`, `JsonlSink` (one append per event) | 25.2 |

The kernel adds about 16–25 µs per step. A single LLM call takes 10⁵–10⁶ µs, so the runtime's
own overhead is far below 0.1% of an LLM-driven step. These figures come from one machine, so
treat them as an order of magnitude.
