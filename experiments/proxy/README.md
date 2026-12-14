# Record/replay proxy (RR-003)

Built 2026-11-30. File: `experiments/proxy/proxy.mjs` (Node, stdlib only). Binds 127.0.0.1. pi reaches it through the cerebras provider `baseUrl` override in `models.json` (`http://127.0.0.1:<port>/v1`). pi itself is unchanged.

Activation: `source /Users/tung491/orca/projects/fast_harness/experiments/env.sh` (Node v26.3.0).

## Record mode (live path, adds no pacing)
```
PROXY_MODE=record PROXY_PORT=18555 PROXY_REC_DIR=/abs/recordings/<task>/rec<k> \
  PROXY_UPSTREAM=https://api.cerebras.ai node /Users/tung491/orca/projects/fast_harness/experiments/proxy/proxy.mjs
```
- Each upstream chunk goes to pi as it arrives. The request path is kept, so `/v1/chat/completions` goes to `https://api.cerebras.ai/v1/chat/completions`. Request headers (including Authorization) are forwarded but **never written to disk or logs**. `accept-encoding` is removed, so the stored SSE is raw.
- For request n (from 1), it writes `NNNN.req.json` (request body), `NNNN.sse` (exact response bytes), `NNNN.meta.json` (status, content-type, x-ratelimit-* response headers, sha256 of request and response, usage, TTFT measured at the proxy, per-chunk arrival offsets), and appends to `manifest.json`. Everything is written after each request, so an interrupted recording is still usable up to its last finished request.
- `proxy_record.jsonl` logs, per request, `added_latency_ms`: dispatch (body received -> upstream request sent), first_byte_forward, total_write_ms, end_forward, and ttft_path (= dispatch + first_byte_forward).
- Requests other than chat/completions pass through and are not recorded.

## Replay mode (paced, no API calls)
```
PROXY_MODE=replay PROXY_PORT=18555 PROXY_REC_DIR=/abs/recordings/<task>/rec<k> PROXY_TPS=300 \
  PROXY_TTFT_MS=recorded PROXY_RUN_DIR=/abs/results/.../rep<k> node .../experiments/proxy/proxy.mjs
```
- The n-th chat request of the run gets recorded response n, byte for byte. Use one proxy process per run, or `POST /__proxy/reset {"run_dir":"/abs"}` to restart the counter and switch the log dir. `GET /__proxy/status` reports state.
- Pacing: wait TTFT (`recorded` = the TTFT recorded for request n, the default; or a number of ms), then stream. N = `usage.completion_tokens` (or the count of token-bearing events if there is no usage). N is spread over the token-bearing SSE events (content / reasoning / tool_call name+arguments) in proportion to their text length (`PROXY_TOKEN_WEIGHT=events` gives 1 token per event instead). Event i is sent at TTFT + C_{i-1}/R. Trailing events (finish, usage, [DONE]) are sent at TTFT + N/R. Timing uses absolute deadlines, and events that are already due are coalesced into one write.
- Divergence: the sha256 of each replayed request body is compared with the recorded one. `proxy.jsonl` gets `diverged` per request, plus the first differing message index when it diverged. `replay_summary.json` (rewritten after each request) holds n_requests, n_diverged, first_divergent_index and n_exhausted. A request past the end of the recording gets HTTP 500 and counts as diverged and exhausted. Tools are re-executed by pi for real, so tool output can differ from the recording.

## Tests (offline, mock provider only; no Cerebras calls)
- `node .../experiments/proxy/test/run_tests.mjs`: results in `test/results/tests.json`, all pass.
  - T1: synthetic response of 1,000 tokens, TTFT 200 ms, 3 reps at each of 30/100/300/1000 tok/s. Largest error in generation duration (first token -> end vs N/R) = **0.165%** (limit 5%). Bytes served were identical to the recording in every rep.
  - T2: a changed request body is flagged diverged (msg_index 0). A request past the end of the recording gives 500 and is counted as exhausted.
  - T3: record mode against `mock_provider.mjs`. Bytes delivered to the client equal the saved `.sse`. Wall-clock through the proxy was 6.3 ms over direct (1 sample vs median of 3; no pacing added). The logged ttft_path latency was 2.4 / 0.5 ms. The fake Authorization secret appears nowhere in the recording.
  - T3b: replaying that recording gives identical bytes and 0 divergences.
- `.../experiments/proxy/test/pi_e2e.sh`: real pi 1.7.0 -> record proxy -> mock (2 requests, 1 bash tool call), then pi replayed at 1000 and 30 tok/s. pi rc 0, 2/2 requests, 0 divergences, and the tool was re-executed. Result: `test/work/pi_e2e/result.json`.

## Caveats
- Recorded TTFT is measured at the proxy: from the end of the request body to the first token-bearing chunk. It includes the network round trip to Cerebras.
- `served_tps` in the log is noisy for very short responses (for example 8 tokens at 1000 tok/s = 8 ms target, measured 1232 tok/s). Accuracy was checked on 1,000 tokens.
- Divergence is a byte-level hash. Any field pi changes between runs counts. With the mock it was 0, but the live baseline has not been checked yet.
- Record mode has not been run against live Cerebras (quota reserved for a sibling task). TLS forwarding to https://api.cerebras.ai is therefore untested.
