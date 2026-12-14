#!/bin/bash
# DRIVER COPY (2026-11-30, experiment-runner, OpenRouter replay sweep). Source: experiments/tb2/replay_all.sh (unchanged).
# Changes vs source: (1) speed rotation per (repeat, task position) instead of per repeat only: speeds SPL=(30 100 300 1000),
#   first speed of task i in repeat r = SPL[(r-1+i) mod 4], then cyclic; (2) host-sleep invalidation cap 3 (was 2): a cell
#   whose run window contains a pmset Sleep entry is moved to _invalid/<key>__attemptN and re-run, kept as final (valid=false)
#   after 3 invalidated attempts; (3) per-session attempt cap 8 (was 6) to accommodate cap 3. Everything else identical.
# replay_all.sh - resumable paced-replay sweep of the 10 BASELINE live recordings (RP-004 section 3/4, Amendments 1-2).
# Owner: experiment-runner. 10 tasks x 4 speeds (30,100,300,1000 tok/s) x 3 repeats = 120 runs, STRICTLY one at a time.
# Each run: experiments/tb2/run_task.sh replay <tps> <task> <run-dir> <recording> with FH_TIMEOUT_POLICY=active,
#   FH_PROXY_TTFT=recorded (replay TTFT = the per-request TTFT measured at the proxy during that task's live recording),
#   REP=<r>; run config (maxTokens, prompt, isolation flags) is taken by run_task.sh from the recording's run dir, so it is
#   the same run config as the recording. NO API calls (replay mode uses a dummy key; client limits 0).
# Order (drift spreading): for r in 1..3 { for task in tasks.json order { for tps in rotation(r) } } so repeat r of every
#   (task,speed) completes before repeat r+1 starts. Speed rotation: r1 30,100,300,1000; r2 100,300,1000,30; r3 300,1000,30,100.
# Run dir: experiments/runs/baseline_replay/<task>/<tps>/rep<r>/ ; run_task.sh writes exit_code LAST in it.
# Resume: a run dir with exit_code is skipped (its record is (re)built if missing). A run dir WITHOUT exit_code (driver or
#   host died mid-run) is moved to experiments/runs/baseline_replay/_interrupted/<task>__<tps>__rep<r>__attemptN and re-run (logged).
#   A finished run with exit_code != 0 or timed out is KEPT and flagged, never re-run.
# Per-run record: results/baseline_replay/records/<task>__<tps>__rep<r>.json (four-bucket check, served vs target tok/s,
#   request count vs recording, request-body divergence, pass/fail, wall-clock). DIVERGED_TRAJECTORY flag when the replay's
#   request count differs from the recording (or the recording was exhausted); such runs are kept.
# Status: results/baseline_replay/status.json rebuilt after every run. ALL_DONE written when all 120 have exit_code.
# Concurrency guard: before each run waits while results/baseline_replay/HOLD exists, or another run_task.sh / record_all.sh
#   is alive (logged to results/baseline_replay/driver_waits.jsonl). 1-min load average logged per run.
# Host sleep (added 2026-11-30 after a clamshell sleep 10:59-11:28 UTC): each record checks pmset -g log for Sleep entries
#   inside the run window; HOST_SLEPT runs are moved to experiments/runs/baseline_replay/_invalid/<key>__attemptN (record to
#   results/baseline_replay/records_invalid/) and re-run in place; after 2 invalidations the run is kept, flagged, valid=false.
# Launch (detached): nohup /bin/bash <abs>/experiments/tb2/replay_all.sh >> <abs>/results/baseline_replay/driver.log 2>&1 < /dev/null &
# OPENROUTER RE-ROUTE (2026-11-30, user decision; pre-change driver: replay_all.sh.pre_openrouter). Usage now:
#   replay_all.sh <baseline|fix>   (FH_ARM exported, so run_task.sh replays with the same arm/tool set as the recording)
# Recording for repeat r = experiments/runs/<arm>_live/<task>/rep<r>/recording (3 independent live recordings per task,
# record_all.sh); run dirs experiments/runs/<arm>_replay/<task>/<tps>/rep<r>; results/<arm>_replay/. A recording whose run
# dir has INVALID is not replayed (cell skipped, logged). Route/model/maxTokens come from the recording run (run_task.sh).
# Everything below that says baseline_live/baseline_replay means <arm>_live/<arm>_replay.
set -u
FH_ROOT=/Users/tung491/orca/projects/fast_harness
source "$FH_ROOT/experiments/env.sh"
ARM="${1:?usage: replay_all.sh <baseline|fix>}"; case "$ARM" in baseline|fix) ;; *) echo "arm must be baseline|fix" >&2; exit 2 ;; esac
export FH_ARM="$ARM"
TASKS_JSON="$FH_ROOT/experiments_note/tasks.json"
LIVE="$FH_ROOT/experiments/runs/${ARM}_live"
RUNS="$FH_ROOT/experiments/runs/${ARM}_replay"
RES="$FH_ROOT/results/${ARM}_replay"
RUN_TASK="$FH_ROOT/experiments/tb2/run_task.sh"
mkdir -p "$RUNS" "$RES/records"
WAITS="$RES/driver_waits.jsonl"
log() { echo "[$(date -u +%FT%TZ)] $*"; }
if [ -f "$RES/driver.pid" ] && kill -0 "$(cat "$RES/driver.pid")" 2>/dev/null && [ "$(cat "$RES/driver.pid")" != "$$" ]; then
  log "another replay driver is running (pid $(cat "$RES/driver.pid")); exiting"; exit 3; fi
echo $$ > "$RES/driver.pid"
ACT="colima status >/dev/null 2>&1 || colima start; source $FH_ROOT/experiments/env.sh"
log "driver start pid=$$ arm=$ARM activation: $ACT"
colima status >/dev/null 2>&1 || colima start >/dev/null 2>&1 || log "colima not available"
# keep the host awake while the driver lives (idle/system sleep; a closed lid on battery can still sleep the host, which
# the per-run HOST_SLEPT check catches: such runs are moved to _invalid/ and re-run, at most 2 invalidations per cell)
caffeinate -ims -w $$ >/dev/null 2>&1 &
log "caffeinate -ims -w $$ pid=$!"

# ---------- per-run record (derived from the run dir; idempotent) ----------
mkrecord() { # task tps rep dir t_start t_end load
python3 -I - "$@" "$LIVE" "$RES/records" <<'PY'
import json, os, sys, csv, glob, statistics as st, datetime as dt
task, tps, rep, d, t0, t1, load, live, recdir = sys.argv[1:10]
tps = float(tps)
def J(p, dflt=None):
    try: return json.load(open(p))
    except Exception: return dflt
name = f"{task}__{int(tps)}__rep{rep}.json"
old = J(os.path.join(recdir, name), {}) or {}
if not t0: t0 = old.get("driver_start_utc") or ""
if not t1: t1 = old.get("driver_end_utc") or ""
if not load: load = old.get("load_avg_1m_before") or ""
# host sleep check (added 2026-11-30 after clamshell sleep 10:59-11:28 UTC corrupted two runs): any pmset Sleep entry
# inside [driver_start, driver_end] invalidates the run's timing.
import subprocess, re
sleep_ev, sleep_checked = [], False
try:
    a = dt.datetime.fromisoformat(t0.replace("Z", "+00:00")); b = dt.datetime.fromisoformat(t1.replace("Z", "+00:00"))
    pm = subprocess.run(["pmset", "-g", "log"], capture_output=True, text=True, timeout=120).stdout
    for l in pm.splitlines():
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}) (Sleep)\s", l)
        if not m: continue
        t = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S %z")
        if a <= t <= b: sleep_ev.append(t.astimezone(dt.timezone.utc).isoformat() + " " + l[len(m.group(0)):].strip()[:70])
    sleep_checked = True
except Exception as ex:
    sleep_ev = []; sleep_checked = False
ec = open(os.path.join(d, "exit_code")).read().strip() if os.path.exists(os.path.join(d, "exit_code")) else None
s = J(os.path.join(d, "summary.json"), {}) or {}
rs = J(os.path.join(d, "replay_summary.json"), {}) or {}
bc = J(os.path.join(d, "bucket_check.json"), {}) or {}
B = ["generation_ms", "ttft_roundtrip_ms", "tool_execution_ms", "harness_overhead_ms"]
bp = os.path.join(d, "buckets.csv")
rows = list(csv.DictReader(open(bp))) if os.path.exists(bp) else []
walls = {t["turn"]: t.get("raw_turn_wall_ms") for t in bc.get("turns", [])}
neg, bad_sum, max_err, min_b = 0, 0, 0.0, None
for i, r in enumerate(rows):
    v = [float(r[k]) for k in B]; rl = float(r["rate_limit_wait_ms"])
    if any(x < 0 for x in v) or rl < 0: neg += 1
    mb = min(v); min_b = mb if min_b is None else min(min_b, mb)
    w = walls.get(i)
    if w is None: bad_sum += 1
    else:
        e = abs(sum(v) + rl - w); max_err = max(max_err, e)
        if e > 1.0: bad_sum += 1
bucket_ok = bool(rows) and neg == 0 and bad_sum == 0 and bool(bc.get("bucket_check_pass"))
P = []
pp = os.path.join(d, "proxy.jsonl")
if os.path.exists(pp):
    for l in open(pp):
        try: x = json.loads(l)
        except Exception: continue
        if x.get("mode") == "replay" and "n" in x: P.append(x)
G = [x for x in P if (x.get("recorded_tokens") or 0) > 0 and x.get("gen_served_ms") and x.get("gen_target_ms")]
tok = sum(x["recorded_tokens"] for x in G); gms = sum(x["gen_served_ms"] for x in G); gtg = sum(x["gen_target_ms"] for x in G)
served = (tok / gms * 1000.0) if gms else None
G100 = [x for x in G if x["recorded_tokens"] >= 100]
per_req_err = [abs(x["gen_served_ms"] / x["gen_target_ms"] - 1) * 100 for x in G100]
T = [x for x in P if x.get("ttft_target_ms") is not None and x.get("ttft_served_ms") is not None]
ttft_err = [x["ttft_served_ms"] - x["ttft_target_ms"] for x in T]
rec = os.path.join(live, task, f"rep{rep}", "recording")
man = J(os.path.join(rec, "manifest.json"), {}) or {}
n_rec = rs.get("n_recorded") or man.get("n_requests") or len(glob.glob(os.path.join(rec, "*.meta.json")))
n_req = rs.get("n_requests")
n_exh = rs.get("n_exhausted") or 0
flags = []
if ec is None: flags.append("NO_EXIT_CODE")
elif ec != "0": flags.append("HARNESS_EXIT_" + ec)
if not bucket_ok: flags.append("BUCKET_CHECK_FAIL")
traj_div = (n_req is None) or (n_req != n_rec) or n_exh > 0
if traj_div: flags.append("DIVERGED_TRAJECTORY")
pacing_err = (abs(served / tps - 1) * 100) if served else None
if pacing_err is None or pacing_err > 5.0: flags.append("PACING_ERR_GT_5PCT")
if s.get("agent_timed_out"): flags.append("AGENT_TIMEOUT")
if sleep_ev: flags.append("HOST_SLEPT")
if not sleep_checked: flags.append("HOST_SLEEP_UNCHECKED")
def ts(x):
    try: return dt.datetime.fromisoformat(x.replace("Z", "+00:00"))
    except Exception: return None
out = {"schema": "fh-replay-record/1", "task_id": task, "target_tps": tps, "repeat": int(rep), "run_dir": d,
  "recording_dir": rec, "driver_start_utc": t0 or None, "driver_end_utc": t1 or None, "load_avg_1m_before": load or None,
  "exit_code": ec, "valid": ec == "0" and bucket_ok and not sleep_ev, "flags": flags,
  "host_sleep_checked": sleep_checked, "host_sleep_events": sleep_ev[:20], "n_host_sleep_events": len(sleep_ev),
  "replay_ttft": "recorded: per-request TTFT measured at the proxy during the live recording (FH_PROXY_TTFT=recorded)",
  "ttft_target_ms_median": st.median([x["ttft_target_ms"] for x in T]) if T else None,
  "ttft_target_ms_sum": sum(x["ttft_target_ms"] for x in T) if T else None,
  "ttft_served_minus_target_ms": {"median": st.median(ttft_err) if ttft_err else None, "max": max(ttft_err) if ttft_err else None},
  "pacing": {"target_tps": tps, "served_tps_token_weighted": served, "pacing_err_pct": pacing_err,
             "gen_target_ms_sum": gtg, "gen_served_ms_sum": gms, "tokens_paced": tok, "n_paced_requests": len(G),
             "per_request_err_pct_ge100tok": {"n": len(per_req_err), "median": st.median(per_req_err) if per_req_err else None,
                                              "max": max(per_req_err) if per_req_err else None}},
  "requests": {"replay": n_req, "recorded": n_rec, "n_exhausted": n_exh, "match": not traj_div},
  "request_body_divergence": {"n_diverged": rs.get("n_diverged"), "first_divergent_index": rs.get("first_divergent_index"),
                              "diverged": rs.get("diverged")},
  "buckets": {"check_pass": bucket_ok, "harness_check_pass": bc.get("bucket_check_pass"), "n_turns": len(rows),
              "turns_negative": neg, "turns_sum_err_gt_1ms": bad_sum, "max_abs_sum_err_ms": max_err, "min_bucket_ms": min_b,
              "totals_ms": s.get("bucket_totals_ms"), "share": s.get("bucket_share")},
  "task_pass": s.get("task_pass"), "verifier_reward": s.get("verifier_reward"), "agent_timed_out": s.get("agent_timed_out"),
  "turns": s.get("turns"), "llm_requests_pi": s.get("llm_requests"),
  "wall_s_pi_process": s.get("wall_s_pi_process"), "active_s_pi_process": s.get("active_s_pi_process"),
  "rate_limit_wait_s_replayed": (s.get("rate_limit_wait_ms") or 0) / 1000.0, "verifier_wall_s": s.get("verifier_wall_s"),
  "driver_wall_s": (ts(t1) - ts(t0)).total_seconds() if ts(t0) and ts(t1) else None}
tmp = os.path.join(recdir, name + ".tmp"); json.dump(out, open(tmp, "w"), indent=2); os.replace(tmp, os.path.join(recdir, name))
w = out["wall_s_pi_process"]
print(f"record {name}: valid={out['valid']} flags={','.join(flags) or '-'} served_tps={served and round(served,1)} req={n_req}/{n_rec} body_div={rs.get('n_diverged')} pass={out['task_pass']} pi_wall={w and round(w,1)}")
PY
}

# ---------- status.json (rebuilt from disk) ----------
status() {
python3 -I - "$TASKS_JSON" "$LIVE" "$RUNS" "$RES" <<'PY'
import json, os, sys, glob, datetime, statistics as st
tj, live, runs, res = sys.argv[1:5]
tasks = [t["id"] for t in json.load(open(tj))["tasks"]]
SP = [30, 100, 300, 1000]
def J(p, d=None):
    try: return json.load(open(p))
    except Exception: return d
recs = {}
for p in glob.glob(os.path.join(res, "records", "*.json")):
    r = J(p)
    if r: recs[(r["task_id"], int(r["target_tps"]), r["repeat"])] = r
done = [r for r in recs.values() if r.get("exit_code") is not None]
ovh = [r["driver_wall_s"] - (r.get("wall_s_pi_process") or 0) for r in done if r.get("driver_wall_s")]
ovh_s = st.median(ovh) if ovh else 45.0
model = {}
for t in tasks:
    d = os.path.join(live, t, "rep1"); s = J(os.path.join(d, "summary.json"), {}) or {}
    ct = 0; tt = 0; n429 = 0
    for m in glob.glob(os.path.join(d, "recording", "*.meta.json")):
        mm = J(m, {}) or {}; ct += (mm.get("usage") or {}).get("completion_tokens") or 0; tt += mm.get("ttft_ms") or 0
        if mm.get("status") == 429: n429 += 1
    bt = s.get("bucket_totals_ms") or {}
    model[t] = (ct, tt / 1000.0, ((bt.get("tool_execution") or 0) + (bt.get("harness_overhead") or 0)) / 1000.0, n429)
def pred(t, sp):
    ct, tt, tool, n429 = model[t]
    return min(tt + ct / sp + tool, 915.0) + 60.0 * n429 + ovh_s
cells = {}; tot_s = 0.0; rem_s = 0.0
for t in tasks:
    for sp in SP:
        for rep in (1, 2, 3):
            d = os.path.join(runs, t, str(sp), f"rep{rep}"); r = recs.get((t, sp, rep))
            if r and r.get("exit_code") is not None:
                state = "done"; w = r.get("driver_wall_s") or pred(t, sp)
            elif os.path.exists(os.path.join(d, "exit_code")): state = "done_no_record"; w = pred(t, sp)
            elif os.path.isdir(d): state = "running"; w = pred(t, sp); rem_s += w
            else: state = "pending"; w = pred(t, sp); rem_s += w
            tot_s += w
            e = {"state": state, "run_dir": d}
            if r:
                e.update({k: r.get(k) for k in ("valid", "flags", "exit_code", "task_pass", "wall_s_pi_process", "driver_wall_s")})
                e.update({"served_tps": r["pacing"]["served_tps_token_weighted"], "pacing_err_pct": r["pacing"]["pacing_err_pct"],
                          "requests_replay_vs_recorded": f'{r["requests"]["replay"]}/{r["requests"]["recorded"]}',
                          "n_body_diverged": r["request_body_divergence"]["n_diverged"],
                          "bucket_check_pass": r["buckets"]["check_pass"], "ttft_target_ms_median": r.get("ttft_target_ms_median")})
            cells[f"{t}/{sp}/rep{rep}"] = e
per_task = {}
for t in tasks:
    R = [recs[k] for k in recs if k[0] == t and recs[k].get("exit_code") is not None]
    per_task[t] = {"done": len(R), "valid": sum(1 for r in R if r["valid"]),
                   "diverged_trajectory": sum(1 for r in R if "DIVERGED_TRAJECTORY" in r["flags"]),
                   "runs_with_body_divergence": sum(1 for r in R if (r["request_body_divergence"]["n_diverged"] or 0) > 0),
                   "pacing_err_pct_max": max([r["pacing"]["pacing_err_pct"] for r in R if r["pacing"]["pacing_err_pct"] is not None], default=None),
                   "task_pass": sum(1 for r in R if r.get("task_pass")), "agent_timeouts": sum(1 for r in R if r.get("agent_timed_out"))}
pidf = os.path.join(res, "driver.pid")
out = {"schema": "fh-baseline-replay-status/1", "updated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
       "arm": os.environ.get("FH_ARM", "?"), "levels_tps": SP, "repeats": 3, "runs_total": len(tasks) * len(SP) * 3,
       "runs_done": len(done), "runs_valid": sum(1 for r in done if r["valid"]),
       "runs_diverged_trajectory": sum(1 for r in done if "DIVERGED_TRAJECTORY" in r["flags"]),
       "runs_with_body_divergence": sum(1 for r in done if (r["request_body_divergence"]["n_diverged"] or 0) > 0),
       "pacing_err_pct_max": max([r["pacing"]["pacing_err_pct"] for r in done if r["pacing"]["pacing_err_pct"] is not None], default=None),
       "replay_ttft": "recorded per-request TTFT from each task's live recording (FH_PROXY_TTFT=recorded)",
       "est_hours_total": round(tot_s / 3600.0, 2), "est_hours_remaining": round(rem_s / 3600.0, 2),
       "est_method": "done cells: measured driver wall; other cells: min(sum recorded TTFT + completion_tokens/tps + live tool+overhead time, 915 s) + 60 s per recorded 429 + median per-run setup/verifier overhead (%.0f s)" % ovh_s,
       "interrupted_attempts": sorted(os.path.basename(p) for p in glob.glob(os.path.join(runs, "_interrupted", "*"))),
       "per_task": per_task, "cells": cells, "all_done": os.path.exists(os.path.join(res, "ALL_DONE")),
       "driver_pid": open(pidf).read().strip() if os.path.exists(pidf) else None}
tmp = os.path.join(res, "status.json.tmp"); json.dump(out, open(tmp, "w"), indent=2); os.replace(tmp, os.path.join(res, "status.json"))
PY
}
waitlog() { python3 -I -c 'import json,sys,datetime;print(json.dumps({"ts_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"kind":sys.argv[1],"run":sys.argv[2],"waited_s":float(sys.argv[3]),"reason":sys.argv[4]}))' "$1" "$2" "$3" "$4" >> "$WAITS"; }
others() { pgrep -f 'experiments/tb2/(run_task|record_all)\.sh' | tr '\n' ' '; }
guard() { local id="$1" t0 w; t0=$(date +%s)
  while [ -f "$RES/HOLD" ] || [ -n "$(others)" ]; do sleep 15; done
  w=$(( $(date +%s) - t0 )); if [ $w -gt 0 ]; then waitlog guard "$id" $w "HOLD file or other run_task/record_all process"; log "$id: guard wait $w s"; fi; }
loadavg() { sysctl -n vm.loadavg | awk '{print $2}'; }

trap 'log "driver terminated by signal"; status; rm -f "$RES/driver.pid"; exit 143' TERM INT
TASK_IDS=$(python3 -I -c 'import json,sys;print(" ".join(t["id"] for t in json.load(open(sys.argv[1]))["tasks"]))' "$TASKS_JSON")
log "tasks: $TASK_IDS"
status
SPL=(30 100 300 1000)
for REP in 1 2 3; do
  TI=0
  for T in $TASK_IDS; do
    # rotation per (repeat, task position): first speed = SPL[(REP-1+TI) mod 4], so no speed always runs first
    OFF=$(( (REP - 1 + TI) % 4 )); SPEEDS=""; for k in 0 1 2 3; do SPEEDS="$SPEEDS ${SPL[$(( (OFF + k) % 4 ))]}"; done; TI=$((TI + 1))
    log "rep$REP task $T speed order:$SPEEDS"
    RECD="$LIVE/$T/rep$REP/recording"
    for SP in $SPEEDS; do
      ID="$T/$SP/rep$REP"; D="$RUNS/$T/$SP/rep$REP"; RJ="$RES/records/${T}__${SP}__rep${REP}.json"; KEY="${T}__${SP}__rep${REP}"
      ATT=0
      while :; do
        ATT=$((ATT+1))
        if [ -f "$D/exit_code" ]; then
          if [ ! -f "$RJ" ] || ! grep -q '"host_sleep_checked": true' "$RJ"; then log "$ID: (re)build record: $(mkrecord "$T" "$SP" "$REP" "$D" "" "" "" 2>&1)"; fi
          if grep -q '"HOST_SLEPT"' "$RJ" 2>/dev/null; then
            NI=$(ls -d "$RUNS/_invalid/$KEY"__attempt* 2>/dev/null | wc -l | tr -d ' ')
            if [ "$NI" -ge 3 ]; then log "$ID: HOST_SLEPT again after $NI invalidated attempts -> kept as final (flagged, valid=false)"; break; fi
            NI=$((NI+1)); mkdir -p "$RUNS/_invalid" "$RES/records_invalid"
            mv "$D" "$RUNS/_invalid/$KEY"__attempt$NI; echo "host slept during run (pmset Sleep entries in run window; see record)" > "$RUNS/_invalid/$KEY"__attempt$NI/INVALID
            mv "$RJ" "$RES/records_invalid/$KEY"__attempt$NI.json
            log "$ID: INVALID host sleep -> moved to _invalid/$KEY""__attempt$NI (record -> records_invalid/); re-running"; status
          else log "skip $ID (exit_code present)"; break; fi
        fi
        if [ -d "$D" ]; then
          N=$(ls -d "$RUNS/_interrupted/$KEY"__attempt* 2>/dev/null | wc -l | tr -d ' '); N=$((N+1))
          mkdir -p "$RUNS/_interrupted"; mv "$D" "$RUNS/_interrupted/$KEY"__attempt$N
          log "$ID: run dir without exit_code (interrupted) -> moved to _interrupted/$KEY""__attempt$N; re-running"; fi
        if [ ! -f "$RECD/manifest.json" ]; then log "$ID: NO RECORDING at $RECD -> skipped (cell left pending)"; break; fi
        if [ -f "$LIVE/$T/rep$REP/INVALID" ]; then log "$ID: recording run is INVALID ($(head -c 200 "$LIVE/$T/rep$REP/INVALID")) -> skipped"; break; fi
        [ $ATT -gt 8 ] && { log "$ID: too many attempts in this driver session; leaving cell for next resume"; break; }
        guard "$ID"
        LA=$(loadavg); TS=$(date -u +%FT%TZ)
        log "$ID: start (load1=$LA) cmd: FH_TIMEOUT_POLICY=active FH_PROXY_TTFT=recorded REP=$REP /bin/bash $RUN_TASK replay $SP $T $D $RECD"
        mkdir -p "$(dirname "$D")"
        FH_TIMEOUT_POLICY=active FH_PROXY_TTFT=recorded REP=$REP /bin/bash "$RUN_TASK" replay "$SP" "$T" "$D" "$RECD" >> "$RES/driver.log" 2>&1
        RC=$?; TE=$(date -u +%FT%TZ)
        log "$ID: run_task.sh rc=$RC"
        if [ -f "$D/exit_code" ]; then log "$ID: $(mkrecord "$T" "$SP" "$REP" "$D" "$TS" "$TE" "$LA" 2>&1)"; status
        else log "$ID: no exit_code after run_task.sh (rc=$RC); left for resume"; status; break; fi
      done
      status
    done
  done
  log "repeat $REP pass complete"
done
status
N=$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["runs_done"])' "$RES/status.json")
if [ "$N" = 120 ]; then date -u +%FT%TZ > "$RES/ALL_DONE"; status; log "ALL_DONE (120/120)"; else log "finished loop with $N/120 done"; fi
rm -f "$RES/driver.pid"