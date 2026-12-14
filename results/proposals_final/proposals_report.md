# FastHarness Optimization Proposals Evaluation Report

## 1. Live Experimental Comparison (Native Cerebras via OpenRouter, ~1750 tok/s)
| Arm | n | Pass | Timed Out | Median Wall (s) | HL Diff vs Base (s) [95% CI] | Speedup (Base/Arm) [95% CI] | Median TTFT+RT% | Median Tool% | Requests |
|---|---:|---:|---:|---:|---|---|---:|---:|---:|
| `baseline` | 30 | 14/30 | 5 | 29.77 | — | — | 58.9% | 23.0% | 780 |
| `fix` | 30 | 12/30 | 5 | 33.44 | -2.54 [-20.19, +3.21] | 1.025x [0.836, 1.360] | 57.5% | 20.5% | 790 |
| `opt1_codemode` | 30 | 8/30 | 1 | 43.37 | -10.25 [-90.04, +19.21] | 1.306x [0.666, 2.270] | 63.3% | 21.2% | 956 |
| `opt2_nonblocking` | 21 | 9/21 | 0 | 77.53 | -0.59 [-346.10, +24.24] | 0.989x [0.695, 1.583] | 65.3% | 15.7% | 1052 |
| `opt3_warm` | 30 | 11/30 | 5 | 27.64 | -0.32 [-19.09, +6.01] | 1.091x [0.772, 1.880] | 64.7% | 5.7% | 893 |
| `opt4_speculate` | 13 | 4/13 | 3 | 33.16 | -0.13 [-110.51, +2.61] | 1.000x [0.751, 1.694] | 60.4% | 18.2% | 388 |
| `opt6_protocol` | 18 | 5/18 | 6 | 29.04 | -0.15 [-16.89, +432.73] | 1.000x [0.371, 1.868] | 61.8% | 18.0% | 339 |
| `opt7_compact` | 30 | 12/30 | 3 | 27.49 | -5.02 [-49.69, +1.83] | 1.092x [0.836, 1.567] | 62.0% | 19.5% | 987 |
| `opt_all` | 25 | 5/25 | 1 | 55.08 | -34.92 [-367.34, +18.23] | 1.656x [0.869, 2.971] | 67.9% | 9.1% | 968 |

## 1b. Balanced `rep1` Comparison (All 10 Frozen Tasks Complete in Every Arm, n=10)
| Arm | n | Pass | Timed Out | Median Wall (s) | HL Diff vs Base (s) [95% CI] | Speedup (Base/Arm) [95% CI] | Requests |
|---|---:|---:|---:|---:|---|---|---:|
| `baseline` | 10 | 5/10 | 2 | 29.22 | — | — | 255 |
| `fix` | 10 | 5/10 | 2 | 28.90 | -2.49 [-39.46, +2.60] | 1.009x [0.801, 1.209] | 266 |
| `opt1_codemode` | 10 | 3/10 | 0 | 43.37 | -19.95 [-426.78, +72.29] | 0.923x [0.248, 4.342] | 298 |
| `opt2_nonblocking` | 10 | 5/10 | 0 | 59.70 | -2.30 [-473.18, +72.31] | 0.971x [0.502, 2.840] | 551 |
| `opt3_warm` | 10 | 3/10 | 2 | 82.93 | +3.34 [-321.86, +762.34] | 0.928x [0.146, 2.145] | 449 |
| `opt4_speculate` | 10 | 4/10 | 1 | 26.80 | -1.26 [-388.79, +2.39] | 1.083x [0.865, 2.322] | 281 |
| `opt6_protocol` | 10 | 2/10 | 2 | 28.39 | -7.18 [-428.64, +322.95] | 1.309x [0.440, 2.888] | 198 |
| `opt7_compact` | 10 | 4/10 | 1 | 24.37 | -4.26 [-490.68, +2.41] | 1.092x [0.715, 2.411] | 284 |
| `opt_all` | 10 | 2/10 | 0 | 43.35 | -14.63 [-413.32, +38.97] | 1.681x [0.718, 3.932] | 362 |

## 2. Mechanism Diagnostics
- **baseline**: execs=908, med_tool_ms=194.0, codemode=0, async_detach=0 (overlap=0.0s), warm_hits=0/0, warm_search=0, spec_hits=0 (overlap=0.0s), conn_reused=0/0, compacted=0 (saved 0 chars), buckets_ok=True, cerebras_ok=True
- **fix**: execs=984, med_tool_ms=179.0, codemode=12, async_detach=0 (overlap=0.0s), warm_hits=0/0, warm_search=0, spec_hits=0 (overlap=0.0s), conn_reused=0/0, compacted=0 (saved 0 chars), buckets_ok=True, cerebras_ok=True
- **opt1_codemode**: execs=7738, med_tool_ms=107.0, codemode=925, async_detach=0 (overlap=0.0s), warm_hits=0/0, warm_search=0, spec_hits=0 (overlap=0.0s), conn_reused=0/0, compacted=0 (saved 0 chars), buckets_ok=True, cerebras_ok=True
- **opt2_nonblocking**: execs=1045, med_tool_ms=179.0, codemode=0, async_detach=61 (overlap=4588.916s), warm_hits=0/0, warm_search=0, spec_hits=0 (overlap=0.0s), conn_reused=0/0, compacted=0 (saved 0 chars), buckets_ok=True, cerebras_ok=True
- **opt3_warm**: execs=30, med_tool_ms=62.0, codemode=0, async_detach=0 (overlap=0.0s), warm_hits=107/226, warm_search=54, spec_hits=0 (overlap=0.0s), conn_reused=0/0, compacted=0 (saved 0 chars), buckets_ok=True, cerebras_ok=True
- **opt4_speculate**: execs=481, med_tool_ms=165.0, codemode=0, async_detach=0 (overlap=0.0s), warm_hits=0/0, warm_search=0, spec_hits=142 (overlap=22.211s), conn_reused=0/0, compacted=0 (saved 0 chars), buckets_ok=True, cerebras_ok=True
- **opt6_protocol**: execs=18, med_tool_ms=139.0, codemode=0, async_detach=0 (overlap=0.0s), warm_hits=0/32, warm_search=0, spec_hits=0 (overlap=0.0s), conn_reused=321/340, compacted=0 (saved 0 chars), buckets_ok=False, cerebras_ok=True
- **opt7_compact**: execs=1134, med_tool_ms=180.0, codemode=0, async_detach=0 (overlap=0.0s), warm_hits=0/0, warm_search=0, spec_hits=0 (overlap=0.0s), conn_reused=0/0, compacted=112 (saved 1036098 chars), buckets_ok=True, cerebras_ok=True
- **opt_all**: execs=100, med_tool_ms=78.0, codemode=935, async_detach=83 (overlap=9898.557s), warm_hits=99/225, warm_search=75, spec_hits=47 (overlap=0.0s), conn_reused=943/968, compacted=66 (saved 526656 chars), buckets_ok=True, cerebras_ok=True

## 3. Offline Simulation: Proposal #5 (Ask-Before vs. Undo-After)
- Container workspace snapshot (`cp -al`): median **107.59 ms**; rollback: **134.9 ms** (`docker commit`: **744.73 ms**).
- Mutating calls in 30 baseline native runs: **221/753** (29.3%).
- Undo-After speedup vs. Ask-Before (non-timed-out n=25, per-call delay): at 30 tok/s **1.02x–1.61x** (d=1–15s) vs. at native speed **1.27x–6.41x** (d=1–15s).

## 4. Offline & Replay Simulation: Proposal #6 (Provider Colocation & Delta-Append Prefill)
- Real paced-replay colocation @ 1000 tok/s (n=8 non-timed-out tasks, rep1): recorded ms -> 23.28 s (1.0x), 200 ms -> 16.99 s (1.37x), 100 ms -> 15.37 s (1.515x), 50 ms -> 14.69 s (1.585x)
- Full-corpus native counterfactual (n=25): baseline median 25.85 s -> 50 ms TTFT **15.34 s (1.685x)**, +delta-append 1x slope **15.14 s (1.707x)**.

## 5. Scope, Partial Samples, Censoring & Execution Caveats
- **Sample sizes (stopped at $20.00 OpenRouter account credit exhaustion, $19.82 used):** `baseline` (30), `fix` (30), `opt1_codemode` (30), `opt7_compact` (30), `opt3_warm` (30), `opt_all` (25), `opt2_nonblocking` (21), `opt6_protocol` (18), `opt4_speculate` (13). Because partial arms ran `tasks.json` in `rep1 -> rep2 -> rep3` order, see Section 1b for the balanced 10/10 task `rep1` comparison. To finish the remaining 43 runs after adding OpenRouter credit, run: `/bin/bash experiments/tb2/record_proposals.sh opt6_protocol opt4_speculate opt2_nonblocking opt_all`.
- **Execution concurrency:** `baseline`, `fix`, `opt1_codemode`, `opt7_compact`, `opt3_warm`, and `opt6_protocol` (runs 1–12) executed serialized (one container at a time). Remaining runs of `opt6_protocol` (13–18), `opt4_speculate`, `opt2_nonblocking`, and `opt_all` ran concurrently (2–4 way on the 4-CPU / 8 GB Colima VM), which can introduce Rosetta CPU/I/O contention in `tool_execution` times compared to serialized runs.
- **Emulation & right-censoring:** All TB2 containers target `linux/amd64` and run under Rosetta emulation on macOS `arm64`. Timed-out runs (`agent_timed_out=True`) are right-censored lower bounds on wall-clock and tool execution; both all-run and non-timed-out statistics are reported.
