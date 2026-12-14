#!/bin/bash
# record_all.sh - resumable live recording driver, OpenRouter route (pinned to Cerebras), one arm per invocation.
# Rewritten 2026-11-30 for the OpenRouter re-route (user decision); pre-change driver: record_all.sh.pre_openrouter.
# Usage: record_all.sh <baseline|fix> [n_reps=3]
#   e.g. /bin/bash /Users/tung491/orca/projects/fast_harness/experiments/tb2/record_all.sh baseline >> /Users/tung491/orca/projects/fast_harness/results/baseline_live/driver.log 2>&1 < /dev/null
# Each run: FH_ARM=<arm> FH_MODE=live FH_TIMEOUT_POLICY=active PACING_LABEL=native REP=<r>
#   experiments/tb2/run_task.sh record <task> experiments/runs/<arm>_live/<task>/rep<r>   (route openrouter = run_task.sh default:
#   pi -> record proxy -> https://openrouter.ai/api/v1, model openai/gpt-oss-120b, provider {"only":["cerebras/fp16"],
#   "allow_fallbacks":false}, pi default maxTokens, skills off, active-time timeout; codemode off (baseline) / on (fix)).
# Order: for r in 1..n_reps { for task in experiments_note/tasks.json order } (rep r of every task before rep r+1).
# Skips a run dir with exit_code. A run dir without exit_code (interrupted) is classified INVALID.
# Credit guard: before every run GET https://openrouter.ai/api/v1/key (experiments/tb2/or_credit.mjs; logged to
#   results/<arm>_live/credit.jsonl); if limit_remaining < FH_CREDIT_FLOOR_USD (default 1.00) or the check fails 3 times
#   in a row, writes results/<arm>_live/CREDIT_STOP and exits 0 (resume = rerun the same command).
#   A 402 response inside a run also stops the driver after that run.
# Classification: INVALID if the harness/pi died (setup exit 10-16, pi crash, bucket failure, no reward), the agent ended on a
#   provider/transport error, or run_task.sh wrote <run>/INVALID (a response not served by Cerebras / unattributed). First
#   INVALID -> moved to experiments/runs/<arm>_live/_invalid/<task>__rep<r>/attempt1 and re-recorded once; a second INVALID
#   stays in place (final). Agent failure / agent timeout = VALID, never re-run.
# HOLD file results/<arm>_live/HOLD pauses before the next run. status.json rebuilt from disk after every step;
#   ALL_DONE when every task x rep has exit_code. Keys: only run_task.sh / or_credit.mjs read .env; this driver never does.
set -u
FH_ROOT=/Users/tung491/orca/projects/fast_harness
source "$FH_ROOT/experiments/env.sh"
ARM="${1:?usage: record_all.sh <arm> [n_reps]}"; NREP="${2:-3}"
case "$ARM" in baseline|fix|opt1_codemode|opt2_nonblocking|opt3_warm|opt4_speculate|opt6_protocol|opt7_compact|opt_all) ;; *) echo "invalid arm: $ARM" >&2; exit 2 ;; esac
TASKS_JSON="$FH_ROOT/experiments_note/tasks.json"
RUNS="$FH_ROOT/experiments/runs/${ARM}_live"
RES="$FH_ROOT/results/${ARM}_live"
RUN_TASK="$FH_ROOT/experiments/tb2/run_task.sh"
FLOOR="${FH_CREDIT_FLOOR_USD:-1.00}"
mkdir -p "$RUNS" "$RES"
log() { echo "[$(date -u +%FT%TZ)] $*"; }
if [ -f "$RES/driver.pid" ] && kill -0 "$(cat "$RES/driver.pid")" 2>/dev/null && [ "$(cat "$RES/driver.pid")" != "$$" ]; then
  log "another driver is running (pid $(cat "$RES/driver.pid")); exiting"; exit 3; fi
echo $$ > "$RES/driver.pid"; rm -f "$RES/CREDIT_STOP"
log "driver start pid=$$ arm=$ARM reps=$NREP floor_usd=$FLOOR activation: colima status || colima start; source $FH_ROOT/experiments/env.sh"
colima status >/dev/null 2>&1 || colima start >/dev/null 2>&1 || log "colima not available"
caffeinate -ims -w $$ >/dev/null 2>&1 &

status() { python3 -I - "$TASKS_JSON" "$RUNS" "$RES" "$ARM" "$NREP" <<'PY'
import json, os, sys, glob, datetime
tj, runs, res, arm, nrep = sys.argv[1:6]; nrep = int(nrep)
tasks = [t["id"] for t in json.load(open(tj))["tasks"]]
def J(p):
    try: return json.load(open(p))
    except Exception: return None
out = {"schema": "fh-live-status/2", "updated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "arm": arm,
       "route": "openrouter (pinned cerebras/fp16, no fallbacks)", "reps": nrep, "runs": {}}
n_done = n_valid = 0; cost = 0.0
for t in tasks:
    for r in range(1, nrep + 1):
        d = os.path.join(runs, t, f"rep{r}"); e = {"run_dir": d}
        e["invalid_attempts"] = sorted(glob.glob(os.path.join(runs, "_invalid", f"{t}__rep{r}", "attempt*")))
        e["sleep_attempts"] = sorted(glob.glob(os.path.join(runs, "_invalid", f"{t}__rep{r}", "sleep_attempt*")))
        if not os.path.isdir(d): e["state"] = "pending"
        elif not os.path.exists(os.path.join(d, "exit_code")): e["state"] = "running"
        else:
            n_done += 1
            inv = os.path.join(d, "INVALID")
            e["state"] = "INVALID_FINAL" if os.path.exists(inv) else "valid"
            if os.path.exists(inv): e["invalid_reason"] = open(inv).read().strip()
            else: n_valid += 1
            s = J(os.path.join(d, "summary.json")) or {}
            e.update({k: s.get(k) for k in ("turns", "llm_requests", "recorded_requests", "input_tokens", "output_tokens", "task_pass",
                      "agent_timed_out", "wall_s_pi_process", "active_s_pi_process", "bucket_check_pass", "provider_pin_ok",
                      "providers_seen", "cost_usd_usage_sum", "n_container_execs")})
            cost += s.get("cost_usd_usage_sum") or 0
        out["runs"][f"{t}/rep{r}"] = e
out.update({"n_runs": len(tasks) * nrep, "n_done": n_done, "n_valid": n_valid, "cost_usd_usage_sum": round(cost, 4),
            "credit_stop": open(os.path.join(res, "CREDIT_STOP")).read().strip() if os.path.exists(os.path.join(res, "CREDIT_STOP")) else None})
tmp = os.path.join(res, "status.json.tmp"); json.dump(out, open(tmp, "w"), indent=2); os.replace(tmp, os.path.join(res, "status.json"))
PY
}

credit_stop() { { echo "stopped_utc=$(date -u +%FT%TZ)"; echo "reason=$1"
  echo "resume_cmd=/bin/bash $FH_ROOT/experiments/tb2/record_all.sh $ARM $NREP >> $RES/driver.log 2>&1 < /dev/null"; } > "$RES/CREDIT_STOP"
  log "CREDIT_STOP: $1"; status; rm -f "$RES/driver.pid"; exit 0; }

credit_guard() { local fails=0 out rem t0; t0=$(date +%s); while [ -f "$RES/HOLD" ]; do sleep 15; done
  [ $(( $(date +%s) - t0 )) -gt 0 ] && log "hold released after $(( $(date +%s) - t0 )) s"
  while :; do
    out=$(node "$FH_ROOT/experiments/tb2/or_credit.mjs" "$RES/credit.jsonl" 2>/dev/null)
    rem=$(python3 -I -c 'import json,sys
try:
    d=json.loads(sys.argv[1]); v=d.get("limit_remaining"); print("" if d.get("status")!=200 or v is None else v)
except Exception: print("")' "$out")
    if [ -n "$rem" ]; then
      log "credit limit_remaining_usd=$rem (floor_usd $FLOOR)"
      if python3 -I -c 'import sys;sys.exit(0 if float(sys.argv[1])<float(sys.argv[2]) else 1)' "$rem" "$FLOOR"; then credit_stop "limit_remaining_usd $rem < floor_usd $FLOOR"; fi
      return 0; fi
    fails=$((fails+1)); log "credit check failed ($fails)"; [ $fails -ge 3 ] && credit_stop "credit check failed 3 times"; sleep 30
  done; }

classify() { python3 -I - "$1" <<'PY'
import json, os, sys, glob, re
d = sys.argv[1]
ec = open(os.path.join(d, "exit_code")).read().strip() if os.path.exists(os.path.join(d, "exit_code")) else None
credit = False
for m in sorted(glob.glob(os.path.join(d, "recording", "*.meta.json"))):
    try: mm = json.load(open(m))
    except Exception: continue
    if mm.get("status") == 402: credit = True
upstream_err = []
pl = os.path.join(d, "proxy.jsonl")
if os.path.exists(pl):
    for l in open(pl):
        try: x = json.loads(l)
        except Exception: continue
        if "upstream_error" in x: upstream_err.append(x["upstream_error"])
last = None
ev = os.path.join(d, "events.jsonl")
if os.path.exists(ev):
    for l in open(ev, errors="ignore"):
        try: x = json.loads(l)
        except Exception: continue
        if x.get("type") == "message_end" and (x.get("message") or {}).get("role") == "assistant": last = x["message"]
reason = None
if ec is None: reason = "interrupted: no exit_code (driver/host died mid-run)"
elif ec in ("10", "11", "12", "13", "14", "15", "16"): reason = f"harness setup failed exit_code={ec} (see runner.log)"
elif ec == "20": reason = "bucket computation failed (exit_code=20)"
elif ec == "30": reason = "verifier produced no reward.txt (exit_code=30)"
elif ec != "0": reason = f"pi process crashed exit_code={ec}"
elif os.path.exists(os.path.join(d, "INVALID")): reason = open(os.path.join(d, "INVALID")).read().strip()
else:
    s = {}
    try: s = json.load(open(os.path.join(d, "summary.json")))
    except Exception: reason = "summary.json missing"
    if reason is None and not s.get("agent_timed_out") and last is not None and last.get("stopReason") == "error":
        msg = re.sub(r"[A-Za-z0-9_\-]{32,}", "[x]", str(last.get("errorMessage", "")))[:140]
        reason = f"agent ended on provider/transport error: {msg}"
        if upstream_err: reason += f" (proxy upstream error: {upstream_err[-1]})"
print(("CREDIT402 " if credit else "") + ("VALID" if reason is None else "INVALID " + reason.replace("\n", " ")))
PY
}

secret_scan() { python3 -I - "$FH_ROOT/.env" "$RES" "$RUNS" <<'PY'
import os, sys
envf, *dirs = sys.argv[1:]; K = []
for l in open(envf):
    if l.startswith(("CEREBRAS_API_KEY=", "OPENROUTER_API_KEY=")):
        v = l.split("=", 1)[1].strip().strip('"').strip("'")
        if v: K.append(v)
bad = []
for top in dirs:
    for root, _, files in os.walk(top):
        for f in files:
            p = os.path.join(root, f)
            try:
                s = open(p, errors="ignore").read()
                if any(k in s for k in K):
                    bad.append(p)
                    for k in K: s = s.replace(k, "[REDACTED]")
                    open(p, "w").write(s)
            except Exception: pass
print("clean" if not bad else "LEAK_REDACTED " + ",".join(bad))
PY
}

# Host-sleep check (added 2026-11-30, baseline_live launch): any pmset Sleep/Wake/DarkWake entry inside [start,end] epoch s
# => the run window is contaminated; the run dir is kept under _invalid/<key>/sleep_attemptN and the cell is re-run
# (at most FH_MAX_SLEEP_RERUNS=3 times, then final INVALID). Prints "SLEPT <first event>" or "awake".
sleep_check() { pmset -g log 2>/dev/null | python3 -I -c '
import sys, re, datetime
s, e = float(sys.argv[1]), float(sys.argv[2]); hit = None
for l in sys.stdin:
    m = re.match(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}) (Sleep|Wake|DarkWake) +\t", l)
    if not m: continue
    t = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S %z").timestamp()
    if s <= t <= e: hit = hit or (m.group(1) + " " + m.group(2))
print("SLEPT " + hit if hit else "awake")' "$1" "$2"; }

trap 'log "driver terminated by signal"; status; rm -f "$RES/driver.pid"; exit 143' TERM INT
TASK_IDS=$(python3 -I -c 'import json,sys;print(" ".join(t["id"] for t in json.load(open(sys.argv[1]))["tasks"]))' "$TASKS_JSON")
log "tasks: $TASK_IDS"; status
for REP in $(seq 1 "$NREP"); do
  for T in $TASK_IDS; do
    D="$RUNS/$T/rep$REP"; KEY="${T}__rep$REP"
    if [ -f "$D/exit_code" ]; then log "skip $T/rep$REP (exit_code present)"; continue; fi
    while :; do
      if [ ! -d "$D" ]; then
        credit_guard
        log "$T/rep$REP: start: FH_ARM=$ARM FH_MODE=live FH_TIMEOUT_POLICY=active PACING_LABEL=native REP=$REP /bin/bash $RUN_TASK record $T $D"
        PRE=$(date +%s); mkdir -p "$RUNS/$T"
        FH_ARM="$ARM" FH_MODE=live FH_TIMEOUT_POLICY=active PACING_LABEL=native REP="$REP" /bin/bash "$RUN_TASK" record "$T" "$D" >> "$RES/driver.log" 2>&1
        log "$T/rep$REP: run_task.sh rc=$? wall=$(( $(date +%s) - PRE )) s"
        SC=$(sleep_check "$PRE" "$(date +%s)"); log "$T/rep$REP: host sleep check -> $SC"
        if [ "${SC%% *}" = SLEPT ]; then
          NS=$(ls -d "$RUNS/_invalid/$KEY"/sleep_attempt* 2>/dev/null | wc -l | tr -d ' ')
          if [ "$NS" -lt "${FH_MAX_SLEEP_RERUNS:-3}" ]; then
            mkdir -p "$RUNS/_invalid/$KEY"; echo "host sleep in run window: $SC" > "$D/INVALID_SLEEP"
            mv "$D" "$RUNS/_invalid/$KEY/sleep_attempt$((NS+1))"; log "$T/rep$REP: host slept -> moved to _invalid/$KEY/sleep_attempt$((NS+1)); re-running"; status; continue
          fi
          echo "host sleep in run window (sleep re-run cap reached): $SC" > "$D/INVALID"; [ -f "$D/exit_code" ] || echo 99 > "$D/exit_code"
          log "$T/rep$REP: host slept again, cap reached -> final INVALID"; status; break
        fi
      fi
      C=$(classify "$D"); log "$T/rep$REP: classify -> $C"
      CR=0; case "$C" in CREDIT402*) CR=1; C="${C#CREDIT402 }";; esac
      if [ "$C" = VALID ]; then break; fi
      REASON="${C#INVALID }"
      NPRIOR=$(ls -d "$RUNS/_invalid/$KEY"/attempt* 2>/dev/null | wc -l | tr -d ' ')
      if [ "$NPRIOR" -ge 1 ]; then
        echo "$REASON" > "$D/INVALID"; [ -f "$D/exit_code" ] || echo 99 > "$D/exit_code"
        log "$T/rep$REP: INVALID again (re-record already used) -> final: $REASON"; status
        [ $CR = 1 ] && credit_stop "HTTP 402 during $T/rep$REP"; break
      fi
      mkdir -p "$RUNS/_invalid/$KEY"; echo "$REASON" > "$D/INVALID"; mv "$D" "$RUNS/_invalid/$KEY/attempt1"
      log "$T/rep$REP: INVALID ($REASON) -> moved to _invalid/$KEY/attempt1; one re-record allowed"; status
      [ $CR = 1 ] && credit_stop "HTTP 402 during $T/rep$REP (re-record pending)"
    done
    log "$T/rep$REP: secret scan $(secret_scan)"; status
  done
done
status
if python3 -I -c 'import json,sys;s=json.load(open(sys.argv[1]));sys.exit(0 if s["n_done"]==s["n_runs"] else 1)' "$RES/status.json"; then
  date -u +%FT%TZ > "$RES/ALL_DONE"; log "ALL_DONE"; else log "loop finished, not all runs done"; fi
rm -f "$RES/driver.pid"
