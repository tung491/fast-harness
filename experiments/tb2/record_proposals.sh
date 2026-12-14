#!/bin/bash
# Resumable orchestrator for the 7 optimization proposal live arms (3 reps x 10 TB2 tasks per arm).
# Usage: record_proposals.sh [arm1 arm2 ...]
# Default order: opt1_codemode opt7_compact opt3_warm opt6_protocol opt4_speculate opt2_nonblocking opt_all
set -u
FH_ROOT=/Users/tung491/orca/projects/fast_harness
REC_ALL="$FH_ROOT/experiments/tb2/record_all.sh"
MASTER_LOG="$FH_ROOT/results/proposals_live_driver.log"
NREP="${FH_NREP:-3}"
mkdir -p "$FH_ROOT/results"

if [ "$#" -gt 0 ]; then
  ARMS=("$@")
else
  ARMS=(opt1_codemode opt7_compact opt3_warm opt6_protocol opt4_speculate opt2_nonblocking opt_all)
fi

log() { echo "[$(date -u +%FT%TZ)] $*" | tee -a "$MASTER_LOG"; }
log "record_proposals start: nrep=$NREP arms=${ARMS[*]}"

for ARM in "${ARMS[@]}"; do
  RES="$FH_ROOT/results/${ARM}_live"
  mkdir -p "$RES"
  if [ -f "$RES/ALL_DONE" ]; then
    log "skip $ARM (ALL_DONE present)"
    continue
  fi
  log "starting arm=$ARM (nrep=$NREP)"
  /bin/bash "$REC_ALL" "$ARM" "$NREP" >> "$RES/driver.log" 2>&1 < /dev/null
  RC=$?
  log "finished arm=$ARM rc=$RC"
  if [ -f "$RES/CREDIT_STOP" ]; then
    log "CREDIT_STOP triggered during $ARM: $(cat "$RES/CREDIT_STOP" | tr '\n' ' ')"
    exit 0
  fi
  if [ "$RC" -ne 0 ]; then
    log "WARNING: record_all.sh $ARM exited with rc=$RC"
  fi
done

date -u +%FT%TZ > "$FH_ROOT/results/PROPOSALS_ALL_DONE"
log "record_proposals ALL_DONE"
