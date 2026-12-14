#!/bin/bash
# Run ONE instrumented pi 1.7.0 invocation and derive the four time buckets.
# Usage: run_pi.sh <run_id> <workdir> <prompt_file> [live|mock]
#   live: provider cerebras / gpt-oss-120b, key read from $FH_ROOT/.env at run time (never logged)
#   mock: same pi + provider id, baseUrl overridden to the local mock (no network, dummy key)
# Env knobs: PI_RPM_LIMIT (default 5 live / 0 mock), PI_EXTRA_EXT (extra -e path, loaded FIRST),
#            PACING_LABEL (free text recorded in meta.json, e.g. "native" or "replay@300tps")
set -u
source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
RUN_ID="$1"; WORKDIR="$2"; PROMPT_FILE="$3"; MODE="${4:-live}"
OUT="$FH_EXP/runs/$RUN_ID"
mkdir -p "$OUT"
rm -f "$OUT/exit_code" "$OUT/timing.jsonl"
EXT="$FH_EXP/instrument/timing-ext.ts"
if [ "$MODE" = "live" ]; then
  AGENT_DIR="$FH_EXP/pi_agent_dir"; RPM="${PI_RPM_LIMIT:-5}"
  if ! grep -q '^CEREBRAS_API_KEY=' "$FH_ROOT/.env"; then echo "no CEREBRAS_API_KEY in .env" >&2; echo 2 > "$OUT/exit_code"; exit 2; fi
  set -a; . "$FH_ROOT/.env"; set +a
else
  AGENT_DIR="$FH_EXP/pi_agent_dir_mock"; RPM="${PI_RPM_LIMIT:-0}"
  export CEREBRAS_API_KEY="mock-not-a-secret"
fi
EXTRA=()
if [ -n "${PI_EXTRA_EXT:-}" ]; then EXTRA=(-e "$PI_EXTRA_EXT"); fi
PI_VERSION=$("$PI_BIN" --version 2>/dev/null)
python3 -I - "$OUT/meta.json" "$RUN_ID" "$MODE" "$WORKDIR" "$PROMPT_FILE" "$PI_VERSION" "$RPM" "${PACING_LABEL:-native}" "${PI_EXTRA_EXT:-}" <<'PY'
import json, sys, datetime
o, rid, mode, wd, pf, ver, rpm, pacing, extra = sys.argv[1:]
json.dump({"run_id": rid, "mode": mode, "workdir": wd, "prompt_file": pf, "pi_version": ver,
           "provider": "cerebras", "model": "gpt-oss-120b", "tools": "read,bash,edit,write",
           "codemode": "disabled (-builtin:codemode, -xt codemode)", "rpm_limit": int(rpm),
           "pacing": pacing, "extra_extension": extra or None,
           "date_utc": datetime.datetime.now(datetime.timezone.utc).isoformat()}, open(o, "w"), indent=2)
PY
cd "$WORKDIR" || { echo 3 > "$OUT/exit_code"; exit 3; }
PI_CODING_AGENT_DIR="$AGENT_DIR" PI_TIMING_LOG="$OUT/timing.jsonl" PI_RPM_LIMIT="$RPM" \
  "$PI_BIN" --mode json --offline --provider cerebras --model gpt-oss-120b \
  --tools read,bash,edit,write --exclude-tools codemode,tool_search \
  ${EXTRA[@]+"${EXTRA[@]}"} -e "$EXT" --session-dir "$OUT/session" \
  "$(cat "$PROMPT_FILE")" > "$OUT/events.jsonl" 2> "$OUT/stderr.log"
RC=$?
python3 -I "$FH_EXP/buckets.py" "$OUT/timing.jsonl" --csv "$OUT/buckets.csv" --json "$OUT/buckets.json" > "$OUT/summary.json" 2> "$OUT/buckets_stderr.log"
BRC=$?
# secret scan: fail loudly (without printing the key) if it leaked into any run artifact
if [ "$MODE" = "live" ]; then
  python3 -I - "$OUT" <<'PY'
import os, sys
k = os.environ.get("CEREBRAS_API_KEY", "")
bad = []
for root, _, files in os.walk(sys.argv[1]):
    for f in files:
        p = os.path.join(root, f)
        try:
            if k and k in open(p, errors="ignore").read(): bad.append(p)
        except Exception: pass
for p in bad:
    s = open(p, errors="ignore").read().replace(k, "[REDACTED]"); open(p, "w").write(s)
print("secret_scan:", "LEAK_REDACTED " + ",".join(bad) if bad else "clean")
PY
fi > "$OUT/secret_scan.txt"
unset CEREBRAS_API_KEY
echo "pi_rc=$RC buckets_rc=$BRC" > "$OUT/rc.txt"
if [ $RC -ne 0 ]; then echo $RC > "$OUT/exit_code"; else echo $BRC > "$OUT/exit_code"; fi
exit "$(cat "$OUT/exit_code")"
