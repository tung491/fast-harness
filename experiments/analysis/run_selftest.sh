#!/bin/zsh
# Reproduce the analysis self-test. No network, no API calls.
# Activation (workspace's own): source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
A=/Users/tung491/orca/projects/fast_harness/experiments/analysis
O=/Users/tung491/orca/projects/fast_harness/results/analysis_selftest
rm -f $A/exit_code
mkdir -p $O
{
  echo "[$(date -u +%FT%TZ)] activation: source /Users/tung491/orca/projects/fast_harness/experiments/env.sh; python3=$(command -v python3) $(python3 --version)"
  rm -rf $O/synthetic_fixture $O/synthetic $O/live_003
  python3 -B $A/make_fixture.py && \
  python3 -B $A/analyze.py --runs /Users/tung491/orca/projects/fast_harness/experiments/runs/pilot/live_003 --out $O/live_003 && \
  python3 -B $A/analyze.py --runs $O/synthetic_fixture --out $O/synthetic && \
  python3 -B $A/selftest.py
  rc=$?
  echo "[$(date -u +%FT%TZ)] selftest rc=$rc"
} > $O/selftest.log 2>&1
echo $rc > $A/exit_code
exit $rc
