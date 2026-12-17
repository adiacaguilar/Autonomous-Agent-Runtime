#!/usr/bin/env bash
# Scripted terminal demo for the README. Real commands, real output.
#   asciinema rec demo/demo.cast --cols 100 --rows 30 -c "bash demo/demo.sh"
#   npx svg-term-cli --in demo/demo.cast --out demo/demo.svg --window --no-cursor
set -uo pipefail
cd "$(dirname "$0")/.."
export UV_NO_PROGRESS=1 PYTHONWARNINGS=ignore
unset UV_NATIVE_TLS

type_cmd() {  # print a prompt and "type" the command, then run it
  printf '\033[1;32m$\033[0m '
  local s="$1"; for ((i = 0; i < ${#s}; i++)); do printf '%s' "${s:i:1}"; sleep 0.02; done
  printf '\n'; sleep 0.3
  eval "$1" 2>/dev/null
  local code=$?; sleep 1.5; return $code
}
say() { printf '\n\033[1;36m# %s\033[0m\n' "$1"; sleep 1.5; }

say "The model is untrusted. The runtime enforces limits the model cannot override."
type_cmd "uv run agent-runtime demo | jq -c '{state, steps, output}'"
type_cmd "AGENT_RUNTIME_MAX_STEPS=1 uv run agent-runtime demo | jq -c '{state, steps, failure}'"

say "A sandboxed tool that never returns is killed; the agent carries on."
type_cmd "uv run python examples/sandboxed_agent.py"

say "Do the guarantees hold under attack? 10,000 fault-injected runs vs a reference model,"
say "then 11 deliberately broken runtimes to prove the check would notice."
type_cmd "uv run python benchmarks/b1_fault_injection.py --no-write | head -3"

say "Sandbox containment, 10 trials per misbehaviour (committed results, re-run in CI):"
type_cmd "jq -r '.cases | to_entries[] | \"\\(.key): \\(.value.contained)/\\(.value.trials)\"' benchmarks/results/b2_sandbox_containment.json"
say "setsid_escape is a known gap: a child in a new session escapes the group kill. Use a container."
sleep 2
