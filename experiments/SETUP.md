# Instrumented pi 1.7.0 harness (wave 1 setup)

Built 2026-11-30. pi stays unmodified. Timing comes only from pi's documented extension events.

## Toolchain
- Activation (prefix every command): `source /Users/tung491/orca/projects/fast_harness/experiments/env.sh`
- pi: `@earendil-works/pi-coding-agent@1.7.0`, installed project-locally in `experiments/node_modules` (`npm install` in experiments/, no global install). Binary: `$PI_BIN` (`pi --version` gives 1.7.0).
- Node v26.3.0 (/opt/homebrew/bin), Python 3.14 (stdlib only), Docker 29.5.2 via Colima (`colima start` after a reboot).
- Isolated pi config dirs, so ~/.pi is never read: `pi_agent_dir/` (live) and `pi_agent_dir_mock/` (mock, `models.json` points cerebras baseUrl at 127.0.0.1:18555).

## Baseline configuration (RR-002a, RR-002c)
`pi --mode json --offline --provider cerebras --model gpt-oss-120b --tools read,bash,edit,write --exclude-tools codemode,tool_search -e instrument/timing-ext.ts`
- codemode is disabled three ways: the `-builtin:codemode` setting, `--exclude-tools`, and pi's own default (inactive). The mock run's request had n_tools=4 (read, bash, edit, write).
- Thinking level is pi's default. The payload showed `reasoning_effort: "medium"` and max_tokens 40960.
- The key is read from the project-root `.env` by `run_pi.sh` at run time only. It is never passed as an argument (no `--api-key`). The extension redacts it from logs. After every live run a scan writes `secret_scan.txt`.

## Run one task
1. Put the task instruction in a file, e.g. `/abs/task/prompt.txt`. Have a working directory ready for the agent.
2. `/Users/tung491/orca/projects/fast_harness/experiments/run_pi.sh <run_id> <abs_workdir> <abs_prompt_file> live`
   - Knobs: `PI_RPM_LIMIT` (client-side request cap, default 5 for live; time spent waiting is logged as rate-limit wait), `PACING_LABEL` (written to meta.json), `PI_EXTRA_EXT` (another extension, loaded before the timing extension).
   - Use mode `mock` for an offline end-to-end test. First start `MOCK_PORT=18555 MOCK_TPS=100 node experiments/mock_provider.mjs`.
3. Outputs go to `experiments/runs/<run_id>/`:
   - `meta.json`: pi version, model, date, rpm, pacing (RR-009)
   - `timing.jsonl`: raw ms events
   - `events.jsonl`: pi's JSON stream
   - `buckets.csv`: one row per turn
   - `buckets.json` and `summary.json`: run totals, tokens, cost, rate-limit wait, between-turn gaps
   - `exit_code`, `rc.txt`, `stderr.log`, `secret_scan.txt`
   - `session/`: pi's session JSONL
   - A waiter can block on `exit_code`.

## Bucket definition (buckets.py; RR-001b)
For each turn [turn_start, turn_end], every instant gets exactly one label, by priority:
1. rate-limit wait (kept separate)
2. tool_execution (union of tool_execution_start..end)
3. generation (first..last streamed token)
4. ttft_roundtrip (before_provider_request..first token, plus last token..assistant message_end)
5. harness_overhead (the remainder)

This makes the four buckets non-negative and sum to turn wall minus rate-limit wait, and the code asserts both. A turn with an HTTP 429 counts entirely as rate-limit wait. So does the retry backoff gap after it. Gaps between turns that are not rate-limit waits are reported as `between_turn_gap_ms`, outside the buckets. Timestamps are `performance.timeOrigin + performance.now()` (epoch ms, sub-ms resolution). Log writes happen right after turn_end, outside the measured turn.

## Tests
- Unit: `python3 -I -m unittest discover -s experiments/tests -v`. 6 tests on synthetic traces, all pass (log: logs/unit_tests.log).
- Offline end-to-end: `runs/mock_e2e_001`, 2 turns, 1 bash tool call. All 8 required events fired.
- Live connectivity check: `live_check.sh` gives `runs/live_check_001`. One request of 74 input and 20 output tokens, HTTP 200. The cap extension `instrument/check-cap.ts` is used only here.

## Caveats and open items
- The live response headers report gpt-oss-120b free-trial limits of 5 req/min, **150 req/hour, 2400 req/day**, 30K tokens/min and 1M tokens/day. The 150/hour cap is not in environment_capabilities.md. A full pi request carries ~6k input tokens (the mock run sent ~24.7 KB of payload per request), so the 30K TPM cap also allows only about 5 requests a minute.
- Terminal-Bench 2.0 is not wired in yet. pi's tools still have to be routed into each task container, for example by running instrumented pi inside the container (docs/containerization.md) or through a docker-exec bash-tool route. Task ids are not chosen yet (RR-002b).
- The replay/pacing proxy (RR-003) is not built yet. `mock_provider.mjs` already serves paced SSE through the same baseUrl override and can be its starting point.
- The extension's own handler cost (one performance.now() and an in-memory push per event) falls inside harness_overhead and has not been measured separately.
