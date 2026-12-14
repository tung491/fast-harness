#!/bin/bash
# Fix arm (Amendment 3, 2026-11-30): identical to run_task.sh except FH_ARM=fix (pi 1.7.0 built-in codemode enabled).
# Same usage as run_task.sh (direct | record | replay). Baseline runs keep calling run_task.sh with FH_ARM unset.
FH_ARM=fix exec /Users/tung491/orca/projects/fast_harness/experiments/tb2/run_task.sh "$@"
