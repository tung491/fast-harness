# OpenRouter (pinned to Cerebras) vs direct Cerebras: probe, 2026-11-30

Reproduce: `bash /Users/tung491/orca/projects/fast_harness/experiments/openrouter/run_probe.sh` (activation: `source /Users/tung491/orca/projects/fast_harness/experiments/env.sh`; Node v26.3.0 fetch, no Docker, no pi). Script: `experiments/openrouter/probe.mjs`. Keys come from the git-ignored .env at run time. They are never logged, and no request header is written. Raw per-request records (request body, response headers minus set-cookie, timings, usage, provider): `results/openrouter_probe/requests.jsonl`.

Requests: 5 to OpenRouter (3 latency, 1 tool call, 1 max_tokens 40960) and 3 to direct Cerebras. All were streamed and all returned HTTP 200. OpenRouter body: `model "openai/gpt-oss-120b"`, `provider {"only":["cerebras/fp16"],"allow_fallbacks":false}`, `reasoning {effort:"low"}`. Direct: `gpt-oss-120b`, `reasoning_effort "low"`. Latency prompt (identical on both routes): "Write exactly five plain sentences about rivers. No lists, no headings." with max_tokens 300 and temperature 0. Routes were interleaved (OR, direct, OR, direct, ...).

## 1. Does the pin hold? PASS
Every one of the 5 OpenRouter responses carried `"provider":"Cerebras"` in each SSE chunk. There was no fallback and no error. The follow-up `GET /api/v1/generation?id=` returned 404 for every id about 4 s after the requests (the stats were not indexed yet). Provider attribution therefore rests on the SSE `provider` field, which is OpenRouter's documented per-response routing report. Both routes returned the same 105-token completion (17 reasoning tokens) with the same text, which fits the same backend.

## 2. Limits
- OpenRouter key (`GET /api/v1/key`, ids stripped, see `key_info.json`): limit $10, no reset, spend $0.0702, **remaining $9.93**. Not free tier, not BYOK. The deprecated `rate_limit` field reads requests -1 / 10s.
- OpenRouter responses carry **no x-ratelimit-* headers**, only `x-generation-id` and `x-openrouter-release`. Cerebras quota on this route belongs to OpenRouter's own Cerebras account, not our free-trial key (is_byok false). So the direct trial limits (5 RPM, 150 req/h, 2400 req/day, 30K TPM, 1M TPD) should not apply. Nothing was reported, and our probe did not test OpenRouter's own per-provider throttling.
- Direct Cerebras headers matched the known trial limits: limit-requests minute/hour/day 5/150/2400, tokens minute/hour/day 30000/1000000/1000000. Remaining after the 3 direct requests: 2397 req/day and 147 req/hour.
- Cost: gpt-oss-120b via Cerebras on OpenRouter costs $0.0001071 per latency request (81 in, 105 out), which implies about $0.35/M input and $0.75/M output.

## 3. Latency (n=3 per route; median; TTFT = request send -> first token-bearing chunk, reasoning included)
| route | label | HTTP | provider | TTFT ms | gen ms (first->last token) | total ms | completion tok | tok/s | finish |
|---|---|---|---|---|---|---|---|---|---|
| openrouter | latency_1 | 200 | Cerebras | 661 | 61 | 729 | 105 | 1727 | stop |
| direct | latency_1 | 200 | (direct) | 402 | 38 | 479 | 105 | 2774 | stop |
| openrouter | latency_2 | 200 | Cerebras | 349 | 62 | 418 | 105 | 1683 | stop |
| direct | latency_2 | 200 | (direct) | 325 | 54 | 382 | 105 | 1938 | stop |
| openrouter | latency_3 | 200 | Cerebras | 338 | 130 | 468 | 105 | 808 | stop |
| direct | latency_3 | 200 | (direct) | 360 | 29 | 414 | 105 | 3599 | stop |
| openrouter | tools | 200 | Cerebras | 369 | 30 | 402 | 31 | 1028 | tool_calls |
| openrouter | max_tokens_40960 | 200 | Cerebras | 358 | 5 | 365 | 20 | 4410 | stop |

| median (n=3) | TTFT ms | tok/s | total ms |
|---|---|---|---|
| OpenRouter -> Cerebras | 349 | 1683 | 468 |
| direct Cerebras | 360 | 2774 | 414 |

Caveats. n=3 per route, from one client location at one time of day, so it supports no claim beyond "same order of magnitude". The first OpenRouter TTFT (661 ms) looks like a cold connection/TLS setup. The other two were about 340-350 ms, the same as direct (325-402 ms). tok/s comes from 105 tokens arriving over 29-130 ms, so it is set by chunk coalescing and network jitter and is not a decode-rate measurement. The OpenRouter generation window was roughly 2x longer in this sample (median 62 vs 38 ms), which fits an extra relay hop, but n=3 cannot separate that from noise. Use longer outputs before relying on any tok/s figure.

## 4. Capabilities via OpenRouter (pinned)
- Tool calling: **accepted**. With one function tool `get_weather` and tool_choice auto, the stream returned `get_weather({"city":"Paris"})` with finish_reason `tool_calls`, served by Cerebras.
- max_tokens 40960: **accepted**. HTTP 200, "OK", 20 completion tokens, served by Cerebras. No 16384-token TPM reservation applies here, since there are no rate-limit headers. Whether OpenRouter caps output below 40960 for this endpoint was not tested, because a long generation was out of budget.

## 5. How to point pi 1.7.0 at it (from pi docs; UNTESTED, pi was not run)
- **Option A, the built-in `openrouter` provider with pinning** (docs/providers.md "OpenRouter"; docs/models-configuration.md `compat.openRouterRouting`, "sent as the provider field in the OpenRouter API request body"; schema fields include `only` and `allow_fallbacks`). In the isolated agent dir's `models.json`:
  `{"providers":{"openrouter":{"modelOverrides":{"openai/gpt-oss-120b":{"compat":{"openRouterRouting":{"only":["cerebras/fp16"],"allow_fallbacks":false}}}}}}}`
  Then run `pi --provider openrouter --model openai/gpt-oss-120b` with `OPENROUTER_API_KEY` in env. Unverified points: whether `compat` is honoured inside `modelOverrides` for a built-in model (docs show `compat` on custom models and provider level), and whether `--offline`/PI_OFFLINE=1 blocks the `/models/user` model-list refresh so the model is missing from the cached list. Also, pi sends session-affinity `x-session-id` headers to OpenRouter by default (`sendSessionAffinityHeaders`).
- **Option B, record proxy as baseUrl** (docs/models.md: "To route a built-in provider through a proxy, set only its baseUrl"): `{"providers":{"openrouter":{"baseUrl":"http://127.0.0.1:<port>/api/v1", ...openRouterRouting as above}}}` with `PROXY_UPSTREAM=https://openrouter.ai`. The proxy keeps the request path, so the upstream path is `/api/v1/chat/completions`. docs/providers.md says that with a proxy baseUrl the `/models/user` check fails and pi lists every OpenRouter model, which is harmless. Recorded SSE would then carry OpenRouter's `provider` field, and the recordings would differ from direct-Cerebras recordings in model id, request body (`provider` field) and headers, so they are not interchangeable for replay. The proxy README says TLS forwarding through the record proxy has not been run live.
- Not covered: TPM behaviour under pi's ~6K-token prompts on OpenRouter, and OpenRouter-side 429s under sustained load.
