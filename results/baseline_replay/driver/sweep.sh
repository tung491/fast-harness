#!/bin/bash
# sweep.sh - baseline replay sweep (120 runs) then fix-arm replay sweep (120 runs), strictly sequential, one run at a time.
# Each arm: resumable driver /Users/tung491/orca/projects/fast_harness/results/baseline_replay/driver/replay_all.sh <arm>; up to 3 driver sessions per arm (resume) until <arm> ALL_DONE.
# ALL_DONE: results/baseline_replay/ALL_DONE (baseline 120 done), results/fix_replay/ALL_DONE (fix 120 done = very end).
set -u
FH_ROOT=/Users/tung491/orca/projects/fast_harness
DRV=/Users/tung491/orca/projects/fast_harness/results/baseline_replay/driver/replay_all.sh
log() { echo "[$(date -u +%FT%TZ)] sweep: $*"; }
echo $$ > $FH_ROOT/results/baseline_replay/sweep.pid
log "start pid=$$"
for ARM in baseline fix; do
  RES=$FH_ROOT/results/${ARM}_replay; mkdir -p $RES
  for S in 1 2 3; do
    [ -f $RES/ALL_DONE ] && break
    log "$ARM driver session $S"
    /bin/bash $DRV $ARM >> $RES/driver.log 2>&1 < /dev/null
    log "$ARM driver session $S exit rc=$?"
  done
  [ -f $RES/ALL_DONE ] && log "$ARM ALL_DONE" || log "$ARM NOT complete after 3 sessions (see $RES/status.json)"
done
log "end"; rm -f $FH_ROOT/results/baseline_replay/sweep.pid
