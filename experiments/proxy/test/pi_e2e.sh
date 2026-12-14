#!/bin/bash
# End-to-end: real pi 1.7.0 -> proxy(record) -> mock provider, then pi -> proxy(replay @ 1000 and 30 tok/s).
# Offline only. Outputs under experiments/proxy/test/work/pi_e2e/. Writes .../pi_e2e/result.json.
set -u
source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
T=/Users/tung491/orca/projects/fast_harness/experiments/proxy/test
W=$T/work/pi_e2e; rm -rf "$W"; mkdir -p "$W/agent" "$W/wd"
PPORT=18655; MPORT=18656
cp "$FH_EXP/pi_agent_dir_mock/settings.json" "$W/agent/"; echo '{}' > "$W/agent/auth.json"
printf '{"providers":{"cerebras":{"baseUrl":"http://127.0.0.1:%s/v1"}}}\n' $PPORT > "$W/agent/models.json"
export CEREBRAS_API_KEY="mock-not-a-secret"
runpi() { # $1 = out dir
  mkdir -p "$1"; ( cd "$W/wd" && PI_CODING_AGENT_DIR="$W/agent" PI_TIMING_LOG="$1/timing.jsonl" PI_RPM_LIMIT=0 \
    "$PI_BIN" --mode json --offline --provider cerebras --model gpt-oss-120b --tools read,bash,edit,write \
    --exclude-tools codemode,tool_search -e "$FH_EXP/instrument/timing-ext.ts" --session-dir "$1/session" \
    "List the files here." > "$1/events.jsonl" 2> "$1/stderr.log" ); echo $? > "$1/pi_rc"; }
waitport() { for i in $(seq 1 50); do grep -q "_PORT=" "$1" 2>/dev/null && return 0; sleep 0.1; done; return 1; }
MOCK_PORT=$MPORT MOCK_TPS=100 node "$FH_EXP/mock_provider.mjs" > "$W/mock.log" 2>&1 & MP=$!
PROXY_MODE=record PROXY_PORT=$PPORT PROXY_REC_DIR="$W/rec" PROXY_UPSTREAM="http://127.0.0.1:$MPORT" node "$T/../proxy.mjs" > "$W/proxy_record.out" 2>&1 & PP=$!
waitport "$W/mock.log"; waitport "$W/proxy_record.out"
runpi "$W/record"; kill $PP $MP; wait $PP $MP 2>/dev/null
for TPS in 1000 30; do
  PROXY_MODE=replay PROXY_PORT=$PPORT PROXY_REC_DIR="$W/rec" PROXY_TPS=$TPS PROXY_RUN_DIR="$W/replay_$TPS" node "$T/../proxy.mjs" > "$W/proxy_replay_$TPS.out" 2>&1 & PP=$!
  waitport "$W/proxy_replay_$TPS.out"; runpi "$W/replay_$TPS"; kill $PP; wait $PP 2>/dev/null
done
python3 -I - "$W" <<'PY'
import json, os, sys
W = sys.argv[1]; m = json.load(open(f"{W}/rec/manifest.json"))
o = {"recorded_requests": m["n_requests"], "record_pi_rc": int(open(f"{W}/record/pi_rc").read())}
for t in ("1000", "30"):
    s = json.load(open(f"{W}/replay_{t}/replay_summary.json"))
    logs = [json.loads(l) for l in open(f"{W}/replay_{t}/proxy.jsonl")]
    tools = sum(1 for l in open(f"{W}/replay_{t}/events.jsonl") if '"tool_execution_end"' in l)
    o[f"replay_{t}"] = {"pi_rc": int(open(f"{W}/replay_{t}/pi_rc").read()), "n_requests": s["n_requests"], "n_diverged": s["n_diverged"],
        "tool_executions": tools, "served_tps": [l.get("served_tps") for l in logs], "divergence": [l.get("divergence") for l in logs if l.get("diverged")]}
rec_logs = [json.loads(l) for l in open(f"{W}/rec/proxy_record.jsonl")]
o["record_added_latency_ttft_path_ms"] = [l["added_latency_ms"]["ttft_path"] for l in rec_logs if "added_latency_ms" in l]
o["pass"] = o["record_pi_rc"] == 0 and all(o[f"replay_{t}"]["pi_rc"] == 0 and o[f"replay_{t}"]["n_requests"] == o["recorded_requests"] and o[f"replay_{t}"]["tool_executions"] >= 1 for t in ("1000", "30"))
json.dump(o, open(f"{W}/result.json", "w"), indent=2); print(json.dumps(o))
PY
