#!/bin/bash
# Run ONE Terminal-Bench 2.0 task through instrumented, unmodified pi 1.7.0, tools routed into a fresh
# task container, then the task's own verifier. Reusable by later stages.
# Usage: run_task.sh <task-id> <abs-out-dir> [baseUrl]                     (direct; unchanged)
#        run_task.sh record <task-id> <abs-out-dir>                       (pi -> record proxy -> Cerebras; recording
#                                                                          saved under <out-dir>/recording)
#        run_task.sh replay <tok/s> <task-id> <abs-out-dir> <abs-rec-dir>  (pi -> proxy serving <rec-dir> paced at
#                                                                          <tok/s>; NO API calls; tools re-executed in a
#                                                                          fresh task container; dummy key, never the real one)
#   baseUrl: optional override for pi's cerebras provider (e.g. http://127.0.0.1:PORT/v1 for the record/replay proxy)
# Record/replay knobs: FH_UPSTREAM (record upstream origin, default https://api.cerebras.ai; FH_MODE=mock + a local
#            mock origin rehearses offline), FH_PROXY_TTFT (replay TTFT: recorded|<ms>, default recorded).
#            Replay defaults: client limits PI_RPM/TPM/RPH_LIMIT = 0 (no API); max_tokens and prompt taken from the
#            recording's run dir (<rec-dir>/../meta.json, <rec-dir>/../prompt.txt) so the request bodies can match.
# FH_PROMPT_FILE: abs path of a prompt to use instead of the task's instruction.md (e.g. a trivial check prompt).
# FH_SKIP_VERIFIER=1: do not run the task verifier (exit_code then does not require reward.txt).
# FH_ARM=baseline|fix (default baseline; added 2026-11-30, Amendment 3). baseline: every code path, flag and output byte as
#   before this switch existed. fix: ONLY enables pi 1.7.0's built-in codemode tool (fix A, results/fix_selection/fix_selection.md):
#   settings.json extensions drops -builtin:codemode (keeps -builtin:tool-search), --tools read,bash,edit,write,codemode,
#   --exclude-tools tool_search; model, maxTokens, isolation flags, extensions, timeout policy unchanged. Wrapper: run_task_fix.sh.
#   Pre-switch script: experiments/tb2/run_task.sh.pre_fixarm. Offline proof: experiments/runs/fix_config_check/.
# RUN CONFIG DEFAULTS (user decision, 2026-11-30; apply to every measured run, both arms; resolved values -> <out>/run_config.json):
#   (a) no host-home content in pi's system prompt: --no-skills --no-context-files --no-prompt-templates --no-themes
#       --no-approve --no-mcp (pi's documented flags), isolated PI_CODING_AGENT_DIR, and PI_PACKAGE_DIR (documented env)
#       pointed at <host-cwd>/pi-package (symlink to the unmodified installed package) so the <docs> block names no path
#       outside the fixed host cwd. Default host cwd: experiments/tb2/_hostcwd (override FH_HOST_CWD).
#   (b) FH_TIMEOUT_POLICY default active (900 s agent limit minus logged rate-limit wait); (c) maxTokens 4096 in every
#   mode (replay: the recording's value); (d) codemode/tool_search disabled, provider cerebras, model gpt-oss-120b.
#   Pre-change script: experiments/tb2/run_task.sh.pre_config. Recordings made before this change will not replay
#   (system prompt differs).
# FH_TIMEOUT_POLICY=wall|active (default active since 2026-11-30 run-config; wall = coreutils timeout on wall-clock agent time).
#            active = wall-clock minus logged rate-limit wait (rate_limit_wait_start/end in timing.jsonl), enforced by
#            experiments/tb2/active_timeout.py; same exit code 124 on timeout. Choice is the user's; recorded in meta.json.
# Env knobs: FH_MODE=live|mock (default live; mock uses a dummy key, needs baseUrl or pi_agent_dir_mock),
#            PI_RPM_LIMIT (client-side cap, default 5 live / 0 mock), PI_TPM_LIMIT (TPM bucket, default 30000 live / 0 mock),
#            PI_RPH_LIMIT (default 145 live / 0 mock) -- both via experiments/tb2/rate-limit-ext.ts, PACING_LABEL (default native), REP (repeat idx),
#            PI_MAX_TOKENS (live default 4096: pi modelOverrides maxTokens for gpt-oss-120b; pi's 40960 default
#            reserves 16384 TPM tokens/request, so any prompt > ~13.6K tokens 429s on the 30K-TPM trial; 0 = pi default)
# FH_ROUTE=openrouter|cerebras (added 2026-11-30, user decision: re-route; DEFAULT openrouter). openrouter: pi's built-in
#   openrouter provider, model openai/gpt-oss-120b, models.json compat.openRouterRouting = PIN on provider and model, and in
#   record mode the proxy (upstream https://openrouter.ai, baseUrl http://127.0.0.1:<port>/api/v1) also injects
#   "provider": PIN into any body lacking it (PROXY_INJECT_JSON) and logs the SSE "provider" of every response
#   (PROXY_REQUIRE_PROVIDER=Cerebras). PIN = {"only":["cerebras/fp16"],"allow_fallbacks":false}. After pi exits,
#   provider_check.json is written; any 200 response not served by Cerebras (or unattributed) => <out>/INVALID.
#   maxTokens: pi default (no override; PI_MAX_TOKENS=N still forces one). Client limits default 0 (no trial TPM/RPM on
#   this route). Key: OPENROUTER_API_KEY read from .env inside the pi subshell only (CEREBRAS_API_KEY unset there); never
#   logged; proxy runs without either key in its env. FH_DEXEC_LOG audit of every docker exec -> <out>/dexec.jsonl.
#   cerebras = the pre-2026-11-30 direct route, unchanged (results archived under */superseded_direct_cerebras/).
#   Pre-change script: experiments/tb2/run_task.sh.pre_openrouter.
# Writes <out-dir>/exit_code LAST. 0 = harness ok (pi exited, buckets computed, verifier ran) regardless of task pass.
set -u
source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
RR=""; RR_TPS=""; REC=""
case "${1:-}" in
  record) RR=record; shift ;;
  replay) RR=replay; RR_TPS="${2:?replay needs <tok/s>}"; shift 2 ;;
esac
TASK="$1"; OUT="$2"; BASEURL=""; MODE="${FH_MODE:-live}"
if [ "$RR" = replay ]; then REC="${3:?replay needs <abs-rec-dir>}"; [ -f "$REC/manifest.json" ] || { echo "no recording at $REC" >&2; exit 2; }
elif [ "$RR" = "" ]; then BASEURL="${3:-}"; fi
TPOL="${FH_TIMEOUT_POLICY:-active}"; case "$TPOL" in wall|active) ;; *) echo "FH_TIMEOUT_POLICY must be wall|active" >&2; exit 2 ;; esac
ARM="${FH_ARM:-baseline}"; case "$ARM" in baseline|fix|opt1_codemode|opt2_nonblocking|opt3_warm|opt4_speculate|opt6_protocol|opt7_compact|opt_all) ;; *) echo "FH_ARM invalid: $ARM" >&2; exit 2 ;; esac
ROUTE="${FH_ROUTE:-openrouter}"
PIN='{"only":["cerebras/fp16"],"allow_fallbacks":false}'
case "$ROUTE" in
  openrouter) PROV=openrouter; MODEL=openai/gpt-oss-120b; UP_DEFAULT=https://openrouter.ai; BSUF=/api/v1; KEYVAR=OPENROUTER_API_KEY; MT_DEFAULT=0 ;;
  cerebras)   PROV=cerebras; MODEL=gpt-oss-120b; UP_DEFAULT=https://api.cerebras.ai; BSUF=/v1; KEYVAR=CEREBRAS_API_KEY; MT_DEFAULT=4096; PIN="" ;;
  *) echo "FH_ROUTE must be openrouter|cerebras" >&2; exit 2 ;;
esac
TB2="$FH_EXP/tb2"; TD="$TB2/tasks/$TASK"
mkdir -p "$OUT"; rm -f "$OUT/exit_code" "$OUT/proxy.jsonl" "$OUT/replay_summary.json" "$OUT/timeout_policy.json" "$OUT/INVALID" "$OUT/provider_check.json" "$OUT/dexec.jsonl"
fail() { echo "FAIL: $2" >> "$OUT/runner.log"; [ -n "${CTR:-}" ] && docker rm -f "$CTR" >/dev/null 2>&1; [ -n "${PROXY_PID:-}" ] && kill "$PROXY_PID" 2>/dev/null; echo "$1" > "$OUT/exit_code"; exit "$1"; }
log() { echo "[$(date -u +%FT%TZ)] $*" >> "$OUT/runner.log"; }
: > "$OUT/runner.log"
log "activation: source $FH_EXP/env.sh ; task=$TASK out=$OUT baseUrl=${BASEURL:-<pi default>} mode=$MODE rr=${RR:-none} tps=${RR_TPS:-} rec=${REC:-} timeout_policy=$TPOL"
if [ "$ARM" != baseline ]; then log "arm=$ARM (FH_ARM=$ARM)"; fi
log "route=$ROUTE provider=$PROV model=$MODEL pin=${PIN:-none}"
[ "$RR" = replay ] && MODE=replay   # replay never uses the real key or the API
[ -f "$TD/task.toml" ] || "$TB2/fetch_task.sh" "$TASK" >> "$OUT/runner.log" 2>&1 || fail 10 "fetch_task"
eval "$(python3 -I - "$TD/task.toml" <<'PY'
import sys, tomllib
t = tomllib.load(open(sys.argv[1], "rb")); e = t["environment"]
print(f'IMAGE={e["docker_image"]}; CPUS={e.get("cpus",1)}; MEM={e.get("memory_mb",2048)}; '
      f'AGENT_TO={int(t["agent"]["timeout_sec"])}; VERIF_TO={int(t["verifier"]["timeout_sec"])}')
PY
)" || fail 11 "parse task.toml"
log "image=$IMAGE cpus=$CPUS mem=$MEM agent_timeout=$AGENT_TO verifier_timeout=$VERIF_TO"
docker image inspect "$IMAGE" >/dev/null 2>&1 || docker pull --platform linux/amd64 "$IMAGE" >> "$OUT/runner.log" 2>&1 || fail 12 "docker pull"
DIGEST=$(docker inspect -f '{{json .RepoDigests}}' "$IMAGE"); WD=$(docker inspect -f '{{.Config.WorkingDir}}' "$IMAGE"); WD="${WD:-/}"
CTR="fh-$TASK-$(date +%s)-$$"
docker run -d --name "$CTR" --platform linux/amd64 --cpus "$CPUS" --memory "${MEM}m" --entrypoint sleep "$IMAGE" infinity >> "$OUT/runner.log" 2>&1 || fail 13 "docker run"
trap 'docker rm -f "$CTR" >/dev/null 2>&1; [ -n "${PROXY_PID:-}" ] && kill "$PROXY_PID" 2>/dev/null' EXIT
docker exec "$CTR" mkdir -p /logs/verifier /logs/agent || fail 13 "container init"
log "container=$CTR workdir=$WD digest=$DIGEST"

# record/replay proxy (127.0.0.1, random port). Started WITHOUT the key in its environment; in record mode the key
# reaches it only as pi's Authorization header, which proxy.mjs forwards but never writes.
PROXY_PID=""
if [ -n "$RR" ]; then
  if [ "$RR" = record ]; then
    REC="$OUT/recording"; rm -rf "$REC"
    if [ -n "$PIN" ]; then PXI="{\"provider\":$PIN}"; PXR=Cerebras; else PXI=""; PXR=""; fi
    PKA=0; if [ "$ARM" = opt6_protocol ] || [ "$ARM" = opt_all ]; then PKA=1; fi
    env -u CEREBRAS_API_KEY -u OPENROUTER_API_KEY PROXY_MODE=record PROXY_PORT=0 PROXY_REC_DIR="$REC" PROXY_LOG="$OUT/proxy.jsonl" \
      PROXY_UPSTREAM="${FH_UPSTREAM:-$UP_DEFAULT}" PROXY_INJECT_JSON="$PXI" PROXY_REQUIRE_PROVIDER="$PXR" PROXY_KEEPALIVE_OPT="$PKA" node "$FH_EXP/proxy/proxy.mjs" > "$OUT/proxy_stdout.log" 2>&1 &
  else
    env -u CEREBRAS_API_KEY -u OPENROUTER_API_KEY PROXY_MODE=replay PROXY_PORT=0 PROXY_REC_DIR="$REC" PROXY_RUN_DIR="$OUT" PROXY_TPS="$RR_TPS" \
      PROXY_TTFT_MS="${FH_PROXY_TTFT:-recorded}" node "$FH_EXP/proxy/proxy.mjs" > "$OUT/proxy_stdout.log" 2>&1 &
  fi
  PROXY_PID=$!
  for i in $(seq 1 100); do grep -q 'PROXY_PORT=' "$OUT/proxy_stdout.log" 2>/dev/null && break; sleep 0.1; done
  PPORT=$(grep -oE 'PROXY_PORT=[0-9]+' "$OUT/proxy_stdout.log" | head -1 | cut -d= -f2)
  [ -n "$PPORT" ] || fail 14 "proxy start"
  BASEURL="http://127.0.0.1:$PPORT$BSUF"
  log "proxy $RR pid=$PROXY_PID port=$PPORT rec=$REC upstream=${FH_UPSTREAM:-$UP_DEFAULT} inject=${PXI:-none} require_provider=${PXR:-none}"
fi
if [ "$RR" = replay ] && [ -z "${PI_MAX_TOKENS:-}" ] && [ -f "$REC/../meta.json" ]; then
  PI_MAX_TOKENS=$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1])).get("max_tokens_override") or 0)' "$REC/../meta.json")
  log "replay: max_tokens from recording meta = $PI_MAX_TOKENS"
fi
# pi config dir: never ~/.pi. Per-run dir with settings.json + models.json only (no auth.json, no key).
MAXTOK="${PI_MAX_TOKENS:-$MT_DEFAULT}"   # cerebras route: 4096 (run-config (c)); openrouter route: 0 = pi default
if [ -z "$BASEURL" ] && [ "$MODE" != "live" ] && [ "$ROUTE" = openrouter ]; then fail 16 "openrouter route: mock mode needs a baseUrl"; fi
if [ -z "$BASEURL" ] && [ "$MODE" != "live" ]; then BASEURL_EFF=$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["providers"]["cerebras"]["baseUrl"])' "$FH_EXP/pi_agent_dir_mock/models.json"); else BASEURL_EFF="$BASEURL"; fi
AGENT_DIR="$OUT/pi_agent_dir"; mkdir -p "$AGENT_DIR"; cp "$FH_EXP/pi_agent_dir/settings.json" "$AGENT_DIR/"
if [ "$ARM" = fix ]; then python3 -I -c 'import json,sys;p=sys.argv[1];s=json.load(open(p));s["extensions"]=[e for e in s.get("extensions",[]) if e!="-builtin:codemode"];json.dump(s,open(p,"w"),indent=2)' "$AGENT_DIR/settings.json" || fail 16 "fix-arm settings"
elif [ "$ARM" = opt1_codemode ] || [ "$ARM" = opt_all ]; then python3 -I -c 'import json,sys;p=sys.argv[1];s=json.load(open(p));s["extensions"]=[e for e in s.get("extensions",[]) if e!="-builtin:codemode"];s["codemode"]={"mode":"only"};json.dump(s,open(p,"w"),indent=2)' "$AGENT_DIR/settings.json" || fail 16 "opt-codemode settings"; fi
python3 -I - "$AGENT_DIR/models.json" "$BASEURL_EFF" "$MAXTOK" "$PROV" "$MODEL" "$PIN" <<'PY'
import json, sys
o, url, mt, prov, model, pin = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5], sys.argv[6]
c = {}; mo = {}
if url: c["baseUrl"] = url
if pin:
    c["compat"] = {"openRouterRouting": json.loads(pin)}; mo["compat"] = {"openRouterRouting": json.loads(pin)}
if mt > 0: mo["maxTokens"] = mt
if mo: c["modelOverrides"] = {model: mo}
json.dump({"providers": {prov: c}} if c else {}, open(o, "w"), indent=2)
PY
mkdir -p "$OUT/pi_config"; cp "$AGENT_DIR/settings.json" "$OUT/pi_config/"; [ -f "$AGENT_DIR/models.json" ] && cp "$AGENT_DIR/models.json" "$OUT/pi_config/"
if [ "$MODE" = "live" ] && [ "$ROUTE" = openrouter ]; then RPM="${PI_RPM_LIMIT:-0}"; TPM="${PI_TPM_LIMIT:-0}"; RPH="${PI_RPH_LIMIT:-0}"
elif [ "$MODE" = "live" ]; then RPM="${PI_RPM_LIMIT:-5}"; TPM="${PI_TPM_LIMIT:-30000}"; RPH="${PI_RPH_LIMIT:-145}"; else RPM="${PI_RPM_LIMIT:-0}"; TPM="${PI_TPM_LIMIT:-0}"; RPH="${PI_RPH_LIMIT:-0}"; fi

PROMPT_SRC="$TD/instruction.md"
if [ -n "${FH_PROMPT_FILE:-}" ]; then PROMPT_SRC="$FH_PROMPT_FILE"
elif [ "$RR" = replay ] && [ -f "$REC/../prompt.txt" ]; then PROMPT_SRC="$REC/../prompt.txt"; fi
PI_VERSION=$("$PI_BIN" --version 2>/dev/null)
# Host cwd is a FIXED empty dir (not under OUT): pi puts it in the system prompt (<cwd> block), so a per-run path
# would make every replayed request body diverge from its recording. Tools never touch it (they run in the container).
HCWD="${FH_HOST_CWD:-$FH_EXP/tb2/_hostcwd}"; mkdir -p "$HCWD"; rm -f "$OUT/timing.jsonl"; log "host_cwd=$HCWD"
# run-config (a): pi's <docs> block names PI_PACKAGE_DIR paths; point it inside the fixed host cwd (symlink, pi unmodified)
PKG_REAL="$FH_EXP/node_modules/@earendil-works/pi-coding-agent"; PI_PKG="$HCWD/pi-package"
[ "$(readlink "$PI_PKG" 2>/dev/null)" = "$PKG_REAL" ] || ln -sfn "$PKG_REAL" "$PI_PKG" || fail 15 "pi-package link"
PI_ISOLATION_FLAGS=(--no-skills --no-context-files --no-prompt-templates --no-themes --no-approve --no-mcp)
TOOLS_EXT="$TB2/docker-tools-ext.ts"; OPT_EXTS=()
case "$ARM" in
  fix)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write,codemode --exclude-tools tool_search)
    TOOLS_META="read,bash,edit,write,codemode (read/bash/edit/write routed into container via docker exec: experiments/tb2/docker-tools-ext.ts; codemode scripts call those same tools)"
    CM_META="enabled (FH_ARM=fix: settings drop -builtin:codemode; --tools +codemode; --exclude-tools tool_search)" ;;
  opt1_codemode)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write,codemode --exclude-tools tool_search)
    OPT_EXTS=(-e "$FH_EXP/optimizations/opt1-codemode-ext.ts")
    TOOLS_META="codemode-only (codemode.mode=only; read/bash/edit/write callable in scripts via docker-tools-ext.ts)"
    CM_META="enabled-only (codemode.mode=only, batching prompt)" ;;
  opt2_nonblocking)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write,bash_start,bash_status,bash_wait,bash_kill --exclude-tools codemode,tool_search)
    TOOLS_EXT="$FH_EXP/optimizations/opt2-nonblocking-ext.ts"
    TOOLS_META="read,bash(non-blocking),edit,write,bash_start,bash_status,bash_wait,bash_kill"
    CM_META="disabled (-builtin:codemode, --exclude-tools codemode,tool_search)" ;;
  opt3_warm)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write,warm_search --exclude-tools codemode,tool_search)
    TOOLS_EXT="$FH_EXP/optimizations/opt3-warm-ext.ts"
    TOOLS_META="read,bash,edit,write,warm_search (persistent in-container daemon + file cache + search index)"
    CM_META="disabled (-builtin:codemode, --exclude-tools codemode,tool_search)" ;;
  opt4_speculate)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write --exclude-tools codemode,tool_search)
    TOOLS_EXT="$FH_EXP/optimizations/opt4-speculate-ext.ts"
    TOOLS_META="read,bash,edit,write (streaming read-only speculation + post-tool file prefetch)"
    CM_META="disabled (-builtin:codemode, --exclude-tools codemode,tool_search)" ;;
  opt6_protocol)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write --exclude-tools codemode,tool_search)
    TOOLS_EXT="$FH_EXP/optimizations/opt6-protocol-ext.ts"
    TOOLS_META="read,bash,edit,write (single-connection container RPC + proxy keep-alive/prewarm)"
    CM_META="disabled (-builtin:codemode, --exclude-tools codemode,tool_search)" ;;
  opt7_compact)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write,read_output --exclude-tools codemode,tool_search)
    OPT_EXTS=(-e "$FH_EXP/optimizations/opt7-compact-ext.ts")
    TOOLS_META="read,bash,edit,write,read_output (compact tool results + handle store)"
    CM_META="disabled (-builtin:codemode, --exclude-tools codemode,tool_search)" ;;
  opt_all)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write,bash_start,bash_status,bash_wait,bash_kill,warm_search,read_output,codemode --exclude-tools tool_search)
    TOOLS_EXT="$FH_EXP/optimizations/combined-tools-ext.ts"
    OPT_EXTS=(-e "$FH_EXP/optimizations/opt1-codemode-ext.ts" -e "$FH_EXP/optimizations/opt7-compact-ext.ts")
    TOOLS_META="combined FastHarness (codemode-only + nonblocking + warm daemon + speculate + proxy keepalive + compact)"
    CM_META="enabled-only (codemode.mode=only + combined extensions)" ;;
  *)
    PI_TOOL_FLAGS=(--tools read,bash,edit,write --exclude-tools codemode,tool_search)
    TOOLS_META="read,bash,edit,write (routed into container via docker exec: experiments/tb2/docker-tools-ext.ts)"
    CM_META="disabled (-builtin:codemode, --exclude-tools codemode,tool_search)" ;;
esac
python3 -I - "$OUT/run_config.json" "$TASK" "$MODE" "${RR:-none}" "$TPOL" "$MAXTOK" "$RPM" "$TPM" "$RPH" "$HCWD" "$PI_PKG" "$AGENT_DIR" "${BASEURL:-}" "$PI_VERSION" "${PI_ISOLATION_FLAGS[*]}" "$ARM" "$ROUTE" "$PROV" "$MODEL" "$PIN" <<'PY'
import json, sys
o, task, mode, rr, tpol, mt, rpm, tpm, rph, hcwd, pkg, adir, url, piv, iso, arm, route, prov, model, pin = sys.argv[1:]
json.dump({"schema": "fh-run-config/1", "decided": "2026-11-30 user run-config (both arms)", "task_id": task, "mode": mode, "rr_mode": rr,
  "route": route, "provider": prov, "model": model, "pi_version": piv, "base_url": url or "pi default",
  "openrouter_provider_pin": json.loads(pin) if pin else None,
  "provider_pin_enforcement": "pi compat.openRouterRouting + proxy PROXY_INJECT_JSON (record) + per-response SSE provider check (INVALID unless all Cerebras)" if pin else None,
  "max_tokens": int(mt) or None, "max_tokens_note": "pi default (no override)" if not int(mt) else "override", "timeout_policy": tpol,
  "timeout_rule": "active: kill when (wall - logged rate_limit_wait) > agent_timeout_sec (task.toml, 900 s for TB2 tasks)" if tpol == "active" else "wall: coreutils timeout on wall-clock",
  "tools": ["read", "bash", "edit", "write"] + (["codemode"] if arm in ("fix", "opt1_codemode", "opt_all") else []),
  "codemode": "enabled-only (codemode.mode=only)" if arm in ("opt1_codemode", "opt_all") else ("enabled (settings -builtin:tool-search only; --tools read,bash,edit,write,codemode; --exclude-tools tool_search)" if arm == "fix" else "disabled (settings -builtin:codemode,-builtin:tool-search; --exclude-tools codemode,tool_search)"),
  "skills": "disabled (--no-skills); host ~/.agents/skills not read", "pi_isolation_flags": iso.split(),
  "pi_agent_dir": adir, "host_cwd": hcwd, "pi_package_dir": pkg + " (symlink to the installed unmodified package)",
  "client_limits": {"rpm": int(rpm), "tpm": int(tpm), "rph": int(rph)},
  **({"arm": "fix", "fix": "A: pi 1.7.0 built-in codemode enabled (Amendment 3)"} if arm == "fix" else ({"arm": arm} if arm != "baseline" else {}))}, open(o, "w"), indent=2)
PY
cp "$OUT/run_config.json" "$OUT/pi_config/run_config.json"
python3 -I - "$OUT/meta.json" <<PY
import json, datetime, subprocess
json.dump({"task_id": "$TASK", "mode": "$MODE", "arm": "$ARM", "pi_package": "@earendil-works/pi-coding-agent",
  "pi_version": "$PI_VERSION", "node_version": subprocess.run(["node","--version"],capture_output=True,text=True).stdout.strip(),
  "route": "$ROUTE", "provider": "$PROV", "model": "$MODEL", "base_url": "$BASEURL" or "pi default",
  "openrouter_provider_pin": json.loads('$PIN') if '$PIN' else None,
  "tools": "$TOOLS_META",
  "codemode": "$CM_META", "rpm_limit": int("$RPM"), "tpm_limit_client": int("$TPM"), "max_tokens_override": int("$MAXTOK") or None, "rph_limit_client": int("$RPH"),
  "pacing": "${PACING_LABEL:-$( [ "$RR" = replay ] && echo "replay_${RR_TPS}" || echo native )}", "level": "${PACING_LABEL:-$( [ "$RR" = replay ] && echo "${RR_TPS}" || echo native )}", "repeat": "${REP:-1}",
  "rr_mode": "${RR:-none}", "replay_tps": float("${RR_TPS:-0}") or None, "replay_ttft": "${FH_PROXY_TTFT:-recorded}" if "$RR" == "replay" else None,
  "recording_dir": "$REC" or None, "timeout_policy": "$TPOL", "run_config": "$OUT/run_config.json", "skills": "disabled (--no-skills)", "host_cwd": "$HCWD", "prompt_file": "${PROMPT_SRC:-}", "verifier_skipped": "${FH_SKIP_VERIFIER:-0}" == "1",
  "tb2_commit": open("$TD/tb2_commit.txt").read().strip(), "docker_image": "$IMAGE", "image_digest": $DIGEST,
  "image_arch": "amd64", "host_arch": "arm64 (Colima vz + Rosetta)", "container": "$CTR", "container_workdir": "$WD",
  "agent_timeout_sec": $AGENT_TO, "verifier_timeout_sec": $VERIF_TO,
  "harness_git_commit": subprocess.run(["git","-C","$FH_ROOT","rev-parse","HEAD"],capture_output=True,text=True).stdout.strip(),
  "date_utc": datetime.datetime.now(datetime.timezone.utc).isoformat()}, open("$OUT/meta.json","w"), indent=2)
PY
cp "$PROMPT_SRC" "$OUT/prompt.txt"; log "prompt=$PROMPT_SRC"
log "pi start"
T0=$(python3 -c 'import time;print(time.time())')
(
  cd "$HCWD" || exit 3
  if [ "$MODE" = "live" ]; then
    grep -q "^$KEYVAR=" "$FH_ROOT/.env" || { echo "no $KEYVAR in .env" >&2; exit 2; }
    set -a; . "$FH_ROOT/.env"; set +a
    if [ "$ROUTE" = openrouter ]; then unset CEREBRAS_API_KEY; else unset OPENROUTER_API_KEY; fi
  elif [ "$MODE" = "replay" ]; then unset CEREBRAS_API_KEY OPENROUTER_API_KEY; export "$KEYVAR=replay-not-a-secret"
  else unset CEREBRAS_API_KEY OPENROUTER_API_KEY; export "$KEYVAR=mock-not-a-secret"; fi
  if [ "$TPOL" = active ]; then TO_CMD=(python3 -I "$TB2/active_timeout.py" --limit "$AGENT_TO" --kill-after 15 --timing "$OUT/timing.jsonl" --report "$OUT/timeout_policy.json" --)
  else TO_CMD=(timeout -k 15 "$AGENT_TO"); fi
  exec env PI_CODING_AGENT_DIR="$AGENT_DIR" PI_PACKAGE_DIR="$PI_PKG" PI_TIMING_LOG="$OUT/timing.jsonl" PI_RPM_LIMIT="$RPM" PI_TPM_LIMIT="$TPM" PI_RPH_LIMIT="$RPH" \
    FH_CONTAINER="$CTR" FH_REMOTE_CWD="$WD" FH_DEXEC_LOG="$OUT/dexec.jsonl" \
    FH_ASYNC_LOG="$OUT/async_jobs.jsonl" FH_WARM_LOG="$OUT/warm_stats.jsonl" FH_SPEC_LOG="$OUT/speculate_stats.jsonl" \
    FH_COMPACT_LOG="$OUT/compact_stats.jsonl" FH_COMPACT_DIR="$OUT/compact_outputs" \
    "${TO_CMD[@]}" "$PI_BIN" --mode json --offline --provider "$PROV" --model "$MODEL" \
    "${PI_TOOL_FLAGS[@]}" "${PI_ISOLATION_FLAGS[@]}" \
    -e "$TOOLS_EXT" ${OPT_EXTS[@]+"${OPT_EXTS[@]}"} -e "$TB2/rate-limit-ext.ts" -e "$FH_EXP/instrument/timing-ext.ts" --session-dir "$OUT/session" \
    "$(cat "$OUT/prompt.txt")"
) > "$OUT/events.jsonl" 2> "$OUT/stderr.log"
RC=$?
T1=$(python3 -c 'import time;print(time.time())')
log "pi exit rc=$RC (124 = agent timeout)"
if [ -n "$PROXY_PID" ]; then kill "$PROXY_PID" 2>/dev/null; wait "$PROXY_PID" 2>/dev/null; log "proxy stopped"; fi
if [ "$RR" = record ]; then
  python3 -I - "$OUT" "$ROUTE" <<'PY' >> "$OUT/runner.log" 2>&1
import json, os, sys, glob
out, route = sys.argv[1:3]
M = []
for p in sorted(glob.glob(os.path.join(out, "recording", "*.meta.json"))):
    try: M.append(json.load(open(p)))
    except Exception: pass
bad = [m["n"] for m in M if m.get("status") == 200 and route == "openrouter" and not (m.get("providers") and all(x == "Cerebras" for x in m["providers"]))]
cost = sum(((m.get("usage") or {}).get("cost") or 0) for m in M)
r = {"route": route, "n_responses": len(M), "providers_seen": sorted({x for m in M for x in (m.get("providers") or [])}),
     "per_request": [{"n": m.get("n"), "status": m.get("status"), "providers": m.get("providers"), "injected": m.get("injected")} for m in M],
     "non_200": [{"n": m.get("n"), "status": m.get("status")} for m in M if m.get("status") != 200],
     "n_injected": sum(1 for m in M if m.get("injected")), "not_cerebras_or_unattributed": bad,
     "pin_ok": (not bad) if route == "openrouter" else None, "cost_usd_sum_usage": round(cost, 6)}
json.dump(r, open(os.path.join(out, "provider_check.json"), "w"), indent=2)
if route == "openrouter" and bad:
    open(os.path.join(out, "INVALID"), "w").write("provider check: responses %s not served by Cerebras (or unattributed); see provider_check.json\n" % bad)
print("provider_check:", "INVALID" if (route == "openrouter" and bad) else "ok", r["providers_seen"], "cost", r["cost_usd_sum_usage"])
PY
fi
python3 -I "$FH_EXP/buckets.py" "$OUT/timing.jsonl" --csv "$OUT/buckets.csv" --json "$OUT/buckets.json" > "$OUT/summary_buckets.json" 2> "$OUT/buckets_stderr.log"; BRC=$?
python3 -I "$TB2/check_buckets.py" "$OUT/timing.jsonl" "$OUT/buckets.csv" "$OUT/bucket_check.json" >> "$OUT/runner.log" 2>&1; CRC=$?
log "buckets rc=$BRC check rc=$CRC; verifier start"
V0=$(python3 -c 'import time;print(time.time())')
if [ "${FH_SKIP_VERIFIER:-0}" = 1 ]; then VRC=-1; echo "verifier skipped (FH_SKIP_VERIFIER=1)" > "$OUT/verifier.log"; mkdir -p "$OUT/verifier"
else
docker cp "$TD/tests" "$CTR:/tests" >> "$OUT/runner.log" 2>&1
docker exec -w "$WD" "$CTR" timeout "$VERIF_TO" bash /tests/test.sh > "$OUT/verifier.log" 2>&1; VRC=$?
mkdir -p "$OUT/verifier"; docker cp "$CTR:/logs/verifier/." "$OUT/verifier/" >> "$OUT/runner.log" 2>&1
fi
V1=$(python3 -c 'import time;print(time.time())')
log "verifier rc=$VRC reward=$(cat "$OUT/verifier/reward.txt" 2>/dev/null)"
docker rm -f "$CTR" >/dev/null 2>&1; trap - EXIT
# secret scan + summary (key read from .env inside python only; never printed)
python3 -I - "$OUT" "$FH_ROOT/.env" "$RC" "$T0" "$T1" "$V0" "$V1" "$VRC" <<'PY' > "$OUT/secret_scan.txt"
import os, sys, json
out, envf, rc, t0, t1, v0, v1, vrc = sys.argv[1:]
K = []
for l in open(envf):
    if l.startswith(("CEREBRAS_API_KEY=", "OPENROUTER_API_KEY=")):
        v = l.split("=", 1)[1].strip().strip('"').strip("'")
        if v: K.append(v)
bad = []
for root, _, files in os.walk(out):
    for f in files:
        p = os.path.join(root, f)
        try:
            s = open(p, errors="ignore").read()
            if any(k in s for k in K):
                bad.append(p)
                for k in K: s = s.replace(k, "[REDACTED]")
                open(p, "w").write(s)
        except Exception: pass
print("secret_scan:", ("LEAK_REDACTED " + ",".join(bad)) if bad else "clean")
PY
python3 -I - "$OUT" "$RC" "$T0" "$T1" "$V0" "$V1" "$VRC" <<'PY'
import json, sys, os
out, rc, t0, t1, v0, v1, vrc = sys.argv[1:]
J = lambda f, d=None: json.load(open(os.path.join(out, f))) if os.path.exists(os.path.join(out, f)) else d
meta, sb, bc = J("meta.json", {}), J("summary_buckets.json", {}), J("bucket_check.json", {})
rw = open(os.path.join(out, "verifier/reward.txt")).read().strip() if os.path.exists(os.path.join(out, "verifier/reward.txt")) else None
s = {"task_id": meta.get("task_id"), "pi_version": meta.get("pi_version"), "model": meta.get("model"), "route": meta.get("route"),
     "provider": meta.get("provider"), "date_utc": meta.get("date_utc"), "pacing": meta.get("pacing"),
     "pi_exit_code": int(rc), "agent_timed_out": int(rc) == 124,
     "wall_s_pi_process": float(t1) - float(t0),
     "agent_span_s": (sb.get("agent_span_ms") or 0) / 1000.0,
     "turns": sb.get("n_turns"), "llm_requests": sb.get("n_requests"), "tool_calls": sb.get("n_tool_calls"),
     "input_tokens": sb.get("input_tokens"), "output_tokens": sb.get("output_tokens"),
     "api_spend_usd": sb.get("cost_usd"), "rate_limit_wait_ms": sb.get("rate_limit_wait_ms"),
     "n_rate_limited_turns": sb.get("n_rate_limited_turns"), "between_turn_gap_ms": sb.get("between_turn_gap_ms"),
     "bucket_totals_ms": sb.get("bucket_totals_ms"), "bucket_share": sb.get("bucket_share"),
     "bucket_check_pass": bc.get("bucket_check_pass", False),
     "verifier_exit_code": int(vrc), "verifier_reward": rw, "task_pass": rw == "1",
     "verifier_wall_s": float(v1) - float(v0), "verifier_output": os.path.join(out, "verifier.log")}
s["rr_mode"] = meta.get("rr_mode"); s["replay_tps"] = meta.get("replay_tps"); s["timeout_policy"] = meta.get("timeout_policy")
rlw = (sb.get("rate_limit_wait_ms") or 0) / 1000.0
s["active_s_pi_process"] = s["wall_s_pi_process"] - rlw
tp = J("timeout_policy.json")
if tp: s["timeout_watchdog"] = tp
rs = J("replay_summary.json")
if rs: s.update({"diverged": rs.get("diverged"), "n_diverged": rs.get("n_diverged"), "first_divergent_index": rs.get("first_divergent_index"),
                 "replay_requests": rs.get("n_requests"), "recorded_requests": rs.get("n_recorded"), "n_exhausted": rs.get("n_exhausted")})
mp = os.path.join(out, "recording", "manifest.json")
if os.path.exists(mp): s["recorded_requests"] = json.load(open(mp)).get("n_requests")
pl = os.path.join(out, "proxy.jsonl")
if os.path.exists(pl):
    L = [json.loads(x) for x in open(pl) if x.strip()]
    s["proxy_requests"] = sum(1 for x in L if "n" in x and "passthrough" not in x)
    s["proxy_status_codes"] = [x.get("status") for x in L if x.get("mode") == "record" and "n" in x]
    s["record_added_latency_ttft_path_ms"] = [x["added_latency_ms"]["ttft_path"] for x in L if "added_latency_ms" in x]
pc = J("provider_check.json")
if pc: s.update({"provider_pin_ok": pc.get("pin_ok"), "providers_seen": pc.get("providers_seen"), "cost_usd_usage_sum": pc.get("cost_usd_sum_usage")})
s["invalid"] = open(os.path.join(out, "INVALID")).read().strip() if os.path.exists(os.path.join(out, "INVALID")) else None
dx = os.path.join(out, "dexec.jsonl")
s["n_container_execs"] = sum(1 for _ in open(dx)) if os.path.exists(dx) else 0
s["arm"] = meta.get("arm")
for mkey, mfile in (("async_log_lines", "async_jobs.jsonl"), ("warm_log_lines", "warm_stats.jsonl"),
                    ("spec_log_lines", "speculate_stats.jsonl"), ("compact_log_lines", "compact_stats.jsonl")):
    mp2 = os.path.join(out, mfile)
    if os.path.exists(mp2): s[mkey] = sum(1 for _ in open(mp2))
json.dump(s, open(os.path.join(out, "summary.json"), "w"), indent=2)
PY
echo "pi_rc=$RC buckets_rc=$BRC check_rc=$CRC verifier_rc=$VRC" > "$OUT/rc.txt"
if [ $RC -ne 0 ] && [ $RC -ne 124 ]; then E=$RC; elif [ $BRC -ne 0 ]; then E=20; elif [ "${FH_SKIP_VERIFIER:-0}" != 1 ] && [ ! -f "$OUT/verifier/reward.txt" ]; then E=30; else E=0; fi
log "exit_code=$E"
echo $E > "$OUT/exit_code"
exit $E
