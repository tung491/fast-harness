#!/bin/bash
# Reproduce: bash /Users/tung491/orca/projects/fast_harness/experiments/openrouter/run_probe.sh
set -u
source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
OUT=/Users/tung491/orca/projects/fast_harness/results/openrouter_probe
mkdir -p "$OUT"; rm -f "$OUT/exit_code" "$OUT/requests.jsonl"
node /Users/tung491/orca/projects/fast_harness/experiments/openrouter/probe.mjs "$OUT" > "$OUT/probe_stdout.log" 2>&1
echo $? > "$OUT/probe_rc"
