# Cerebras free-trial TPM accounting probe (2026-11-30)

Five one-shot `curl` chat/completions requests (gpt-oss-120b, prompt 70 tokens unless noted), reading `x-ratelimit-remaining-tokens-minute` (limit 30000). Key read from .env inside the shell only.

| probe | max_tokens | prompt tokens | remaining after | implied charge at request start |
|---|---|---|---|---|
| a | 20 | 70 | 29979 | ~21 |
| b (2 s later) | 10000 | 70 | 19999 | ~10000 |
| c | 20 | 3071 | 24728 | prompt counted (after b's refund) |
| d (62 s idle) | 40960 | 70 | 13615 | 16385 = min(max_tokens, 16384) + 1 |
| e (62 s idle) | 8192 | 70 | 21807 | 8193 |

Reading (approximate): at request start the provider reserves min(max_tokens, 16384) output tokens and counts prompt tokens, **cached tokens included** (pilot live_001 request 2 consumed ~6.1K with 5.8K cached), against a 30000-token bucket that refills at ~500 tok/s; unused reservation is refunded at completion. pi 1.7.0's default max_tokens for gpt-oss-120b is 40960, so each request reserves 16384 and any request with a prompt above ~13.6K tokens returns 429 `token_quota_exceeded` whatever the wait. pi 1.7.0 ended the agent on that 429 in live_001/live_002 (no retry); in live_003 it retried after a 429 at turn 23.
Per-request ceiling with maxTokens=4096: prompt about 25.9K tokens or less. live_003 hit it from turn ~15 on (prompts 26-27K after build logs), so every later request waited a full ~62 s refill.
