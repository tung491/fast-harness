# Quota projection after the pilot (RP-004 section 7 / spec Risks), 2026-11-30

Source run: experiments/runs/pilot/live_003 (sqlite-with-gcov, baseline, native Cerebras, harness v3). It is the only live run that got past the TPM failure, and it was cut off by the 900 s agent timeout, so these per-run numbers are a **lower bound** for a run that finishes.

## Observed per live run
| quantity | value |
|---|---|
| LLM requests | 25 |
| tokens processed (uncached in + cache read + out) | 82,205 + 315,520 + 3,518 = 401,243 |
| API spend (pi cost model) | $0.1418 |
| agent wall-clock | 900 s (timeout), of which 734 s (82%) was rate-limit wait |
| verifier + container setup | about 62 s |

## Observed quota (response headers, gpt-oss-120b free trial)
5 req/min, 150 req/h, 2400 req/day, 30K tokens/min (counts cached prompt tokens plus a min(max_tokens,16384) reservation, see tpm_probe.md), 1M tokens/h, 1M tokens/day. Trial credit $5.00, about $0.16 used by the pilot (3 live attempts + probes), so about $4.84 left. 14 days remain to 2026-12-14.

## Projection (assume the TPD count includes cached tokens, as the TPM count does)
| plan | live runs | requests | tokens | days at 1M TPD | spend | vs quota |
|---|---|---|---|---|---|---|
| baseline 10 tasks x 3 live repeats (the default) | 30 | 750 | 12.0M | 12.0 | $4.26 | uses 12 of 14 days and 88% of the credit for the baseline alone |
| default, baseline + fix arm (protocol section 7 formula: 10+10 x 3) | 60 | 1500 | 24.1M | 24.1 | $8.51 | **exceeds** both the days left (14) and the credit ($4.84) |
| step (ii): 1 live per task, baseline + fix arm | 20 | 500 | 8.0M | 8.0 | $2.84 | fits (8 of 14 days, 59% of the credit) |
| step (ii), baseline only | 10 | 250 | 4.0M | 4.0 | $1.42 | fits |

Requests per hour (150) and per day (2400) do not bind: 25 requests per run over 15 min or more is 100/h or less.

## Decision required by the pre-registered fallback
The projected live total for the default plan exceeds the remaining days' quota and the credit, so **fallback step (ii) applies**: reduce LIVE recordings to 1 per task and take the 3 repeats at the replay stage (API-free). With step (ii) the projection fits, so step (iii) (asking the user about qwen-3.8-27b) is **not** triggered by the totals.

## Caveats the next stage must handle (not decided here)
1. **TPM ceiling per request.** Under the 30K TPM cap a request whose prompt plus min(max_tokens,16384) goes over 30K is refused no matter how long the client waits. pi's default max_tokens (40960) caps the prompt at about 13.6K tokens. Pilot live_003 overrode maxTokens to 4096 (cap about 25.9K), which is a deviation from "pi defaults" (run_protocol section 2) and needs a dated amendment. Even so, live_003 reached the ceiling at turn ~15, and every later request waited a full ~62 s refill. Long-context tasks may be unrunnable on this tier. This feasibility problem is separate from the totals and is the user's call: step (iii) or a paid tier.
2. **Agent timeout vs rate-limit wait.** The 900 s TB2 agent timeout counts rate-limit wait (82% in live_003), so on this tier the agent can run out of time before it can solve the task. The run therefore measures provider throttling, not the agent's ability, and live task success is quota-distorted. Candidate amendment: stop the agent clock during logged rate-limit waits.
3. **Lower bound.** live_003 timed out, so a run that finishes needs more requests and tokens than these numbers. The step-(ii) margin is about 1.7x on days and on credit.
4. **No proxy in the live path.** live_003 was not recorded through the RR-003 proxy, so it cannot be replayed. Live baseline recordings must wait until the proxy exists.
