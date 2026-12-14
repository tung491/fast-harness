#!/bin/bash
# ONE minimal live Cerebras connectivity check through instrumented pi (<=~150 tokens total).
set -u
source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
mkdir -p "$FH_EXP/runs/_live_check_wd"
printf 'Reply with the single word OK.' > "$FH_EXP/runs/_live_check_wd/prompt.txt"
PI_EXTRA_EXT="$FH_EXP/instrument/check-cap.ts" PI_RPM_LIMIT=5 PACING_LABEL="connectivity-check" \
  "$FH_EXP/run_pi.sh" live_check_001 "$FH_EXP/runs/_live_check_wd" "$FH_EXP/runs/_live_check_wd/prompt.txt" live
