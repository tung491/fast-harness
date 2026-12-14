# Fix selection (RR-006a) from the native-speed OpenRouter baseline profile (30 recordings)

Date: 2026-11-30 (written 2026-12-01 local). Rule: experiments_note/run_protocol.md section 8 (CONFIRMED BY USER 2026-11-30, unchanged by Amendment 4 item 4), applied literally with the registered statistic: **median bucket share across all turns of all 10 tasks at the fastest speed level**; candidate estimated to remove most of that bucket that fits in three days; ties to the simpler. All three repeats are pooled into the registered statistic (783 non-rate-limited turns).
Level: native = live OpenRouter-to-Cerebras route (Amendment 4 item 6), record mode. Measured generation speed 1750 tok/s pooled (per run 1435 to 2333), above the fastest paced level (1000 tok/s), so native is the fastest speed level (RP section 3 "measured value decides").
Sources: 30 run dirs /Users/tung491/orca/projects/fast_harness/experiments/runs/baseline_live/<task>/rep<k>/ (buckets.csv, summary_buckets.json, timeout_policy.json, timing.jsonl, proxy.jsonl, recording/*.sse, session/*.jsonl, summary.json); /Users/tung491/orca/projects/fast_harness/results/baseline_live/status.json (30/30 valid, bucket_check_pass true for all). _invalid and _driver_backup are not read.
Scripts and data: results/baseline_native/{profile_native.py, profile.json, per_run.csv, per_turn.csv, tool_calls.csv, provider_check.csv, analyze/}, results/fix_selection/{candidates.py, candidates.json}. Reproduction: results/baseline_native/COMMANDS.txt. No number below is copied from results/superseded_direct_cerebras/; that directory supplied the method only.

Shares = bucket / sum of the four buckets over non-rate-limited turns. Rate-limit wait (OpenRouter HTTP 429 back-off) is outside the buckets and shown separately. Limitation (Amendment 4 item 6): the OpenRouter relay hop sits inside ttft_roundtrip.

## 0. Validity checks

- **Served by Cerebras**: every one of the 30 runs passes. Per run: every HTTP 200 response in proxy.jsonl has providers == ["Cerebras"] and provider_ok true; every `"provider"` field in every recorded SSE chunk (27,505 chunks over all recording/*.sse) is "Cerebras"; provider_check.json and status.json agree (provider_pin_ok true). The only non-200 responses are two HTTP 429s (mailman/rep2, sqlite-with-gcov/rep2), which carry no provider and served no tokens. Table: results/baseline_native/provider_check.csv.
- **Bucket integrity**: status.json bucket_check_pass true for 30/30.
- **Timeouts (active-time policy, timeout_policy.json)**: 5 of 30 runs were cut: db-wal-recovery rep1-3 at the 900 s limit (3 runs), and large-scale-text-editing rep1-2 at that task's 1200 s limit (2 runs). The 900 s limit itself cut 3 runs. Other limits on file: mailman 1800 s. Each cut run ended in one long bash call (db-wal: `grep -R ... /` over the whole filesystem, 850-866 s; large-scale-text-editing: a vim macro run, 1115 s and 1197 s), so their tool_execution is right-censored.
- **Task pass (verifier)**: 14 of 30 runs pass (status.json task_pass, equal to summary.json task_pass in all 30 runs and to analyze/runs.jsonl).

## 1. Per-run results (pass/fail, timeout, bucket shares %)

| run | run dir | verifier | timed out (limit s) | ok turns (+RL) | net bucket sum (s) | gen | ttft_roundtrip | tool_exec | harness_ovh | rate-limit wait (s) | agent span (s) | gen tok/s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| db-wal-recovery/rep1 | experiments/runs/baseline_live/db-wal-recovery/rep1/ | fail | **yes** (900) | 56 (+0) | 900.1 | 0.8 | 3.6 | 95.6 | 0.0 | 0.0 | 900.1 | 1565 |
| db-wal-recovery/rep2 | experiments/runs/baseline_live/db-wal-recovery/rep2/ | fail | **yes** (900) | 42 (+0) | 900.1 | 0.7 | 2.2 | 97.2 | 0.0 | 0.0 | 900.1 | 1498 |
| db-wal-recovery/rep3 | experiments/runs/baseline_live/db-wal-recovery/rep3/ | fail | **yes** (900) | 41 (+0) | 900.0 | 0.6 | 2.3 | 97.0 | 0.0 | 0.0 | 900.0 | 1435 |
| extract-elf/rep1 | experiments/runs/baseline_live/extract-elf/rep1/ | pass | no (900) | 8 (+0) | 8.5 | 25.8 | 44.7 | 29.1 | 0.4 | 0.0 | 8.5 | 2090 |
| extract-elf/rep2 | experiments/runs/baseline_live/extract-elf/rep2/ | pass | no (900) | 43 (+0) | 51.1 | 21.5 | 51.0 | 27.2 | 0.3 | 0.0 | 51.1 | 1870 |
| extract-elf/rep3 | experiments/runs/baseline_live/extract-elf/rep3/ | pass | no (900) | 27 (+0) | 26.2 | 20.6 | 51.0 | 28.0 | 0.4 | 0.0 | 26.2 | 1863 |
| large-scale-text-editing/rep1 | experiments/runs/baseline_live/large-scale-text-editing/rep1/ | fail | **yes** (1200) | 16 (+0) | 1200.0 | 0.4 | 0.6 | 98.9 | 0.0 | 0.0 | 1200.0 | 1852 |
| large-scale-text-editing/rep2 | experiments/runs/baseline_live/large-scale-text-editing/rep2/ | fail | **yes** (1200) | 6 (+0) | 1200.2 | 0.1 | 0.2 | 99.8 | 0.0 | 0.0 | 1200.2 | 1942 |
| large-scale-text-editing/rep3 | experiments/runs/baseline_live/large-scale-text-editing/rep3/ | fail | no (1200) | 28 (+0) | 151.7 | 5.3 | 9.2 | 85.4 | 0.1 | 0.0 | 151.7 | 1872 |
| mailman/rep1 | experiments/runs/baseline_live/mailman/rep1/ | fail | no (1800) | 91 (+0) | 265.6 | 6.3 | 30.8 | 62.7 | 0.2 | 0.0 | 265.6 | 1635 |
| mailman/rep2 | experiments/runs/baseline_live/mailman/rep2/ | fail | no (1800) | 86 (+1) | 185.0 | 9.2 | 33.9 | 56.8 | 0.2 | 59.7 | 244.8 | 1699 |
| mailman/rep3 | experiments/runs/baseline_live/mailman/rep3/ | fail | no (1800) | 65 (+0) | 151.9 | 4.9 | 28.5 | 66.5 | 0.1 | 0.0 | 151.9 | 1697 |
| modernize-scientific-stack/rep1 | experiments/runs/baseline_live/modernize-scientific-stack/rep1/ | pass | no (600) | 5 (+0) | 3.4 | 14.1 | 65.8 | 19.2 | 1.0 | 0.0 | 3.4 | 2292 |
| modernize-scientific-stack/rep2 | experiments/runs/baseline_live/modernize-scientific-stack/rep2/ | pass | no (600) | 5 (+0) | 3.6 | 15.3 | 67.0 | 17.1 | 0.7 | 0.0 | 3.6 | 2333 |
| modernize-scientific-stack/rep3 | experiments/runs/baseline_live/modernize-scientific-stack/rep3/ | pass | no (600) | 6 (+0) | 4.2 | 17.4 | 64.1 | 17.7 | 0.7 | 0.0 | 4.2 | 1837 |
| prove-plus-comm/rep1 | experiments/runs/baseline_live/prove-plus-comm/rep1/ | pass | no (900) | 5 (+0) | 4.1 | 20.9 | 51.1 | 27.4 | 0.6 | 0.0 | 4.1 | 1834 |
| prove-plus-comm/rep2 | experiments/runs/baseline_live/prove-plus-comm/rep2/ | pass | no (900) | 7 (+0) | 6.2 | 24.1 | 48.2 | 27.1 | 0.6 | 0.0 | 6.2 | 1929 |
| prove-plus-comm/rep3 | experiments/runs/baseline_live/prove-plus-comm/rep3/ | pass | no (900) | 11 (+0) | 10.6 | 26.7 | 48.0 | 24.9 | 0.4 | 0.0 | 10.6 | 1936 |
| pypi-server/rep1 | experiments/runs/baseline_live/pypi-server/rep1/ | pass | no (900) | 15 (+0) | 25.8 | 14.3 | 28.0 | 57.4 | 0.2 | 0.0 | 25.9 | 1712 |
| pypi-server/rep2 | experiments/runs/baseline_live/pypi-server/rep2/ | pass | no (900) | 15 (+0) | 21.3 | 8.5 | 31.4 | 59.9 | 0.3 | 0.0 | 21.3 | 1835 |
| pypi-server/rep3 | experiments/runs/baseline_live/pypi-server/rep3/ | pass | no (900) | 19 (+0) | 22.0 | 12.9 | 41.8 | 45.0 | 0.3 | 0.0 | 22.0 | 1722 |
| sanitize-git-repo/rep1 | experiments/runs/baseline_live/sanitize-git-repo/rep1/ | fail | no (900) | 17 (+0) | 18.0 | 11.7 | 69.9 | 18.0 | 0.4 | 0.0 | 18.1 | 2243 |
| sanitize-git-repo/rep2 | experiments/runs/baseline_live/sanitize-git-repo/rep2/ | fail | no (900) | 8 (+0) | 10.8 | 20.5 | 64.1 | 15.0 | 0.4 | 0.0 | 10.8 | 2163 |
| sanitize-git-repo/rep3 | experiments/runs/baseline_live/sanitize-git-repo/rep3/ | fail | no (900) | 16 (+0) | 19.7 | 12.1 | 72.1 | 15.4 | 0.3 | 0.0 | 19.7 | 2146 |
| sqlite-db-truncate/rep1 | experiments/runs/baseline_live/sqlite-db-truncate/rep1/ | fail | no (900) | 24 (+0) | 32.6 | 12.1 | 37.5 | 50.1 | 0.3 | 0.0 | 32.6 | 1611 |
| sqlite-db-truncate/rep2 | experiments/runs/baseline_live/sqlite-db-truncate/rep2/ | fail | no (900) | 25 (+0) | 27.0 | 11.5 | 43.8 | 44.4 | 0.4 | 0.0 | 27.0 | 1590 |
| sqlite-db-truncate/rep3 | experiments/runs/baseline_live/sqlite-db-truncate/rep3/ | fail | no (900) | 41 (+0) | 49.3 | 14.4 | 43.7 | 41.5 | 0.3 | 0.0 | 49.3 | 1775 |
| sqlite-with-gcov/rep1 | experiments/runs/baseline_live/sqlite-with-gcov/rep1/ | pass | no (900) | 20 (+0) | 120.0 | 1.3 | 11.9 | 86.7 | 0.1 | 0.0 | 120.1 | 1646 |
| sqlite-with-gcov/rep2 | experiments/runs/baseline_live/sqlite-with-gcov/rep2/ | pass | no (900) | 21 (+1) | 116.7 | 1.3 | 10.7 | 87.9 | 0.1 | 60.7 | 177.4 | 1749 |
| sqlite-with-gcov/rep3 | experiments/runs/baseline_live/sqlite-with-gcov/rep3/ | fail | no (900) | 14 (+0) | 95.4 | 0.8 | 8.5 | 90.6 | 0.1 | 0.0 | 95.4 | 1864 |

Pass count per task (of 3): db-wal-recovery 0; extract-elf 3; large-scale-text-editing 0; mailman 0; modernize-scientific-stack 3; prove-plus-comm 3; pypi-server 3; sanitize-git-repo 0; sqlite-db-truncate 0; sqlite-with-gcov 2. Total 14/30.

## 2. Per-task shares (3 recordings pooled by time) with spread across the 3 recordings

Cell = task-pooled share % [min-max of the 3 per-run shares].

| task | timed-out runs | gen | ttft_roundtrip | tool_exec | harness_ovh | median per-turn ttft_roundtrip share (all turns of the task) |
|---|---|---|---|---|---|---|
| db-wal-recovery | 3 | 0.7 [0.6-0.8] | 2.7 [2.2-3.6] | 96.6 [95.6-97.2] | 0.0 [0.0-0.0] | 62.3 |
| extract-elf | 0 | 21.6 [20.6-25.8] | 50.4 [44.7-51.0] | 27.6 [27.2-29.1] | 0.3 [0.3-0.4] | 52.3 |
| large-scale-text-editing | 2 | 0.6 [0.1-5.3] | 0.9 [0.2-9.2] | 98.5 [85.4-99.8] | 0.0 [0.0-0.1] | 48.9 |
| mailman | 0 | 6.9 [4.9-9.2] | 31.2 [28.5-33.9] | 61.8 [56.8-66.5] | 0.2 [0.1-0.2] | 58.6 |
| modernize-scientific-stack | 0 | 15.7 [14.1-17.4] | 65.5 [64.1-67.0] | 18.0 [17.1-19.2] | 0.8 [0.7-1.0] | 69.1 |
| prove-plus-comm | 0 | 24.8 [20.9-26.7] | 48.7 [48.0-51.1] | 26.0 [24.9-27.4] | 0.5 [0.4-0.6] | 44.5 |
| pypi-server | 0 | 12.1 [8.5-14.3] | 33.4 [28.0-41.8] | 54.2 [45.0-59.9] | 0.3 [0.2-0.3] | 49.2 |
| sanitize-git-repo | 0 | 13.8 [11.7-20.5] | 69.5 [64.1-72.1] | 16.3 [15.0-18.0] | 0.4 [0.3-0.4] | 71.7 |
| sqlite-db-truncate | 0 | 13.0 [11.5-14.4] | 41.9 [37.5-43.8] | 44.8 [41.5-50.1] | 0.3 [0.3-0.4] | 59.4 |
| sqlite-with-gcov | 0 | 1.2 [0.8-1.3] | 10.5 [8.5-11.9] | 88.2 [86.7-90.6] | 0.1 [0.1-0.1] | 62.3 |

## 3. Pooled results, timed-out runs in and out

| statistic | gen | ttft_roundtrip | tool_exec | harness_ovh |
|---|---|---|---|---|
| **median per-turn share, all 30 runs, 783 turns (REGISTERED)** | 10.78 | 58.90 | 23.03 | 0.28 |
| median per-turn share, without the 5 timed-out runs (25 runs, 622 turns) | 10.37 | 57.65 | 22.91 | 0.27 |
| median per-turn share, without the 2 tasks that had timeouts (24 runs, 594 turns) | 10.22 | 58.62 | 23.28 | 0.27 |
| median per-turn share, rep1 only (10 runs, 257 turns) | 9.57 | 61.62 | 22.58 | 0.28 |
| median per-turn share, rep2 only (10 runs, 258 turns) | 11.50 | 57.71 | 22.96 | 0.29 |
| median per-turn share, rep3 only (10 runs, 268 turns) | 10.85 | 56.40 | 23.60 | 0.27 |
| pooled time share, all 30 runs (sensitivity) | 2.03 | 7.38 | 90.54 | 0.05 |
| pooled time share, without timed-out runs (sensitivity) | 7.54 | 27.95 | 64.33 | 0.17 |
| pooled time share, without the 2 tasks with timeouts (sensitivity) | 7.80 | 30.17 | 61.84 | 0.18 |
| pooled time share, rep1 / rep2 / rep3 -> rep1 | 1.70 | 6.83 | 91.43 | 0.04 |
| pooled time share -> rep2 | 1.80 | 6.09 | 92.07 | 0.04 |
| pooled time share -> rep3 | 3.03 | 10.66 | 86.24 | 0.07 |
| median of per-run shares, 30 runs (sensitivity) | 11.90 | 39.66 | 47.55 | 0.28 |
| median of per-run shares, 25 runs without timeouts (sensitivity) | 12.88 | 43.78 | 41.54 | 0.31 |
| median of task-pooled shares, 10 tasks (sensitivity) | 12.53 | 37.67 | 49.51 | 0.29 |

Pooled bucket time, 30 runs: generation 132.6 s, ttft_roundtrip 482.3 s, tool_execution 5913.1 s, harness_overhead 3.1 s. Without timed-out runs: generation 107.9 s, ttft_roundtrip 399.9 s, tool_execution 920.4 s, harness_overhead 2.5 s.
**Rate-limit wait, separate:** 120.4 s in total over 30 runs (1.81% of summed agent span): 59.7 s in mailman/rep2 and 60.7 s in sqlite-with-gcov/rep2, one 429 each; 0 in the other 28 runs. Excluded from every share. Neither run timed out.

## 4. Winning bucket

Registered statistic: **ttft_roundtrip, 58.9%** median per-turn share over all 783 turns of all 30 runs (next non-generation bucket: tool_execution 23.0%). Same winner without timed-out runs (57.7%), without the tasks with timeouts (58.6%), and in each repeat alone (rep1 61.6, rep2 57.7, rep3 56.4%).

What the bucket is, measured over 778 matched requests (timing.jsonl before_provider_request -> first_token vs proxy.jsonl upstream ttft_ms): median pi-side request-to-first-token 547 ms, median upstream TTFT at the proxy 539 ms; local time (pi + proxy) 7.20 s of 482.1 s = 1.49%; the proxy itself adds a median 0.70 ms. So about 99% of the bucket is per-request latency beyond the client (network, OpenRouter relay, Cerebras queueing and prefill). Median per-turn ttft_roundtrip 546 ms vs median tool call 194 ms (86.6% of 753 calls under 1 s).

## 5. Candidates against ttft_roundtrip (spec Assumptions list, none pre-selected)

Denominator: pooled ttft_roundtrip time 482.25 s (30 runs) / 399.90 s (25 runs without timeouts). Per-repeat spread is given where computed.

| # | candidate | est. removed (% of bucket) | arithmetic | evidence | effort (3-day fit) |
|---|---|---|---|---|---|
| A | Fewer round trips via scripted/batched tool calls (pi 1.7.0 built-in **codemode**) | **20.1** lower bound (13.0 without timed-out runs; per rep 24.6 / 15.3 / 19.7). Ceiling 93.4 (92.7) | Lower bound: in each maximal chain of k consecutive turns whose tool calls are all read-only, k-1 requests removed: 162 turns, 96.78 s / 482.25 s = 20.1% (82 turns, 52.15 / 399.90 = 13.0%). Ceiling: every tool turn after the first in a chain of tool turns: 723 turns, 450.38 / 482.25 = 93.4% | Turn chains, ttft per turn and commands **measured**. That the model merges at least read-only chains when codemode is on is **assumed**; the read-only classifier (command-prefix regex in candidates.py) is a heuristic | 1-2 days: built into pi 1.7.0 (environment_capabilities.md row 14: docs only, not exercised); FH_ARM=fix wiring exists in experiments/tb2/run_task.sh with an offline mock check (experiments/runs/fix_config_check/), still to be re-pointed to the OpenRouter route (Amendment 4 handbacks), plus nested tool-call routing into the task container and bucket attribution. **Fits.** |
| B | Non-blocking long-running tools | 0 | Acts on tool_execution only; buckets are a disjoint partition of turn time (RP section 5) | measured (bucket definition) | 2-3 days |
| C | Warm persistent processes | 0 for this bucket | Tool-side only | measured (bucket definition) | 2-3 days |
| D | Speculative execution of read-only tools / prefetch | 0 | Overlaps tool time; does not shorten request-to-first-token | measured (bucket definition) | 3+ days |
| E | Trimming protocol overhead | at most 1.5 | Local (pi + proxy) part of request-to-first-token: 7.20 s / 482.1 s, upper bound (removing all of it) | **measured** (proxy ttft_ms vs timing.jsonl) | 0.5-1 day |
| F | Compact tool results | 1.7 (1.8 without timed-out runs; per rep 1.2 / 1.5 / 2.8) | OLS slope of per-turn ttft on uncached input tokens = 0.0290 ms/token; 50% of 562,756 uncached input tokens removed: 0.0290 x 0.5 x 562756 = 8.17 s; / 482.25 s | slope **measured** (confounded by context length); 50% compaction **assumed** | 1-2 days |

## 6. Chosen fix

**A: fewer round trips by enabling pi 1.7.0's built-in codemode tool.** Its measured lower bound, 20.1% of ttft_roundtrip (13.0% without timed-out runs; lowest single repeat 15.3%), exceeds every other candidate's estimate (F 1.7%, E at most 1.5%, B/C/D 0), and its effort (1-2 days) fits in three days. No tie-break needed. Nothing was implemented here. This is a fresh application to the OpenRouter baseline (Amendment 4 item 4); it happens to name the same fix as the superseded direct-route selection, from independently computed numbers.

## 7. Sensitivity: pooled time share (not the registered rule)

Under pooled time share the largest non-generation bucket is **tool_execution**: 90.5% over 30 runs, 64.3% without timed-out runs, 61.8% without the two tasks with timeouts, and 91.4 / 92.1 / 86.2% per repeat. It is driven by 28 calls of 10 s or more holding 94.0% of tool time (22 calls, 64.9% without timed-out runs): whole-filesystem greps and vim macro runs in the cut runs, apt-get installs, make, and mailman eval.py. The median of per-run shares also picks tool_execution with all 30 runs (47.6 vs 39.7) but ttft_roundtrip without timed-out runs (43.8 vs 41.5).
Tool-side estimates as a share of tool_execution, for reference only: B non-blocking tools could at most touch the 94.0% in long calls (overlap requires independent work; traces are sequential: assumed); C warm processes 117.7 s / 5913.1 s = 2.0% (10.1% without timeouts; floor 186 ms -> 20 ms assumed); D read-only tool time 2645.8 s = 44.7% (mostly the censored greps; 4.9% without timeouts); A tool parallelism 7.7 s.

## 8. What would falsify the choice

1. Fix-arm live recordings show no drop in LLM requests per task, or a ttft_roundtrip saving below 1.5% of the bucket (E's ceiling): the batching assumption behind A's lower bound fails.
2. codemode's nested tool calls cannot be routed into the task container, or instrumented in the four buckets, within three days: the effort estimate fails and the rule falls to the next candidate (F, 1.7%).
3. A hand audit of the 162 merged read-only turns finds most depend on the previous turn's output, pushing A's lower bound below F's 1.7%.
4. The registered statistic recomputed at the fastest paced replay level puts tool_execution above ttft_roundtrip (the bucket choice would flip to the section 7 reading).

Caveats: the read-only classifier is heuristic; censored runs' tool time is a lower bound on true time; 3 recordings per task give spread but not a confidence interval; TTFT includes the OpenRouter hop (Amendment 4 item 6).
