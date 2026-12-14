#!/bin/zsh
# RP-004 full analysis + its self-test. No network, no API calls, never reads .env.
# Activation (workspace's own): source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
A=/Users/tung491/orca/projects/fast_harness/experiments/analysis
O=/Users/tung491/orca/projects/fast_harness/results/final
mkdir -p $O
{
  echo "[$(date -u +%FT%TZ)] activation: source /Users/tung491/orca/projects/fast_harness/experiments/env.sh; python3=$(command -v python3) $(python3 --version)"
  python3 -B $A/full_analysis.py && python3 -B $A/selftest_full.py && python3 -B $A/write_report.py
  rc=$?
  echo "[$(date -u +%FT%TZ)] full analysis + selftest_full rc=$rc"
} > $O/run.log 2>&1
echo $rc > $O/exit_code
exit $rc
