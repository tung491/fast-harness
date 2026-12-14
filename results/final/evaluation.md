# RP-004 independent evaluation (experimental-evaluator)

Date: 2026-12-02. Evaluated: `results/final/analysis.md` against `results/final/run_records.csv`, `results/final/per_turn.csv`, `results/final/paired_pairs.csv`, raw run dirs under `experiments/runs/{baseline_live,fix_live,baseline_replay,fix_replay}/`, `results/fix_selection/fix_selection.md`, `experiments_note/run_protocol.md`, `experiments_note/amendments.md`, `scripts/ralph/research_spec.md`.
Recomputation scripts (scratch, not part of the deliverable): rc1.py to rc5.py in the session scratchpad; all use only run_records.csv, per_turn.csv and raw summary.json / buckets.csv. No file other than this one was edited.

## 1. Verdict in brief

- **Numbers**: every headline number checked reproduces from run_records.csv / per_turn.csv / raw run files. 44 numbers recomputed, 0 mismatches (4 IQR endpoints differ by 0.1 pp, a quantile-method difference, not counted as mismatches). 8 raw run dirs spot-checked against run_records.csv: all fields match exactly.
- **SC-001b (baseline)**: supported, robust to statistic choice and to removing censored runs.
- **Fix (codemode) "no detectable effect"**: arithmetically correct, but the experiment had no power to detect any effect the fix could plausibly produce; it must be framed as an uninformative null on wall-clock plus a clear mechanism failure (requests did not drop, uptake 7/30), not as evidence about codemode's value.
  > **Superseded 2026-12-01 (R3-M1/R3-m4; original kept).** "No power to detect any effect the fix could plausibly produce" and "uninformative null" are superseded for the ceiling: the reported test (exact two-sided Wilcoxon/HL on per-pair paired differences) is not the mean-difference test behind the earlier minimum-detectable-ratio figures. Per power_ceiling.json (native, all 30 pairs): the HL speedup interval [0.836, 1.360] lies below the per-pair ceiling pseudo-medians 1.667 / 1.584 / 1.442 (whole bucket / uniform U / per-run chain C), and the per-pair residual form excludes each (one-sided p 0.0064 / 0.0124 / 0.015). Bootstrap power of the reported test on log ratios is 0.9095 at U and 0.8085 at C (0.605 and 0.593 on raw seconds), but 0.1175 at the uniform lower bound (0.0885 on seconds), so the null is informative about the ceiling and not about the lower bound (selection-time expected gain, per-pair pseudo-median about 1.08x, 1.3-2.5 s per pair). On raw seconds the interval for the saving [-3.2, 20.2] s contains the ceiling's typical saving (U pseudo-median 11.1 s), so a seconds-scale exclusion holds only in the per-pair residual form (U: -7.2 s [-14.6, -0.3], one-sided p 0.024). The null is uninformative only against the lower bound. The mechanism-failure statement (requests 780 vs 790, uptake 7/30) is unchanged. Source: `results/final/power_ceiling.md` / `power_ceiling.json` (results.native.all.reported_test).
- **Amdahl fit**: the <1% predicted-vs-measured agreement on the registered statistic is largely true by construction of paced replay; it is not a validation of the model.
- **Recommendation: APPROVE** RP-004 (all blocking spec items are met and numerically traceable), conditional on the framing corrections F1-F6 in section 5 being carried into RP-005/RP-006. No blocking issue requires new runs.

## 2. Recomputed numbers (observed)

| # | quantity | analysis.md | recomputed | match |
|---|---|---|---|---|
| 1-10 | pooled gen/ttft+rt/tool share, all 10 arm x level cells (e.g. baseline native 2.0/7.4/90.5; fix 30 70.9/3.5/25.5) | as table s1 | identical to 0.1 pp in all 10 cells | yes |
| 11-20 | registered median per-turn non-gen share, 10 cells (baseline 12.8/32.8/59.4/83.0/89.2; fix 10.3/27.4/52.9/77.9/85.7) | as table s1/s2 | identical | yes |
| 21 | turns per cell 783 / 795 / 722 (fix 1000) | 783/795/722 | 783/795/722 | yes |
| 22 | tasks > 50% non-gen at 300 tok/s: baseline 6, fix 5 (1000/native: 10) | 6 / 5 | 6 / 5 | yes |
| 23 | live pass baseline 14/30, fix 12/30 (all levels identical) | 14 / 12 | 14 / 12 at every level | yes |
| 24-25 | live spend USD baseline 3.26, fix 2.80 | 3.26 / 2.80 | 3.262 / 2.800 | yes |
| 26-27 | LLM requests native sum 780 vs 790 | 780 / 790 | 780 / 790 | yes |
| 28-29 | TTFT+rt native sum 482.3 vs 476.4 s | same | 482.3 / 476.4 | yes |
| 30 | codemode: 12 calls, 7/30 runs, 765 top-level calls, 31 nested | same | 12, 7, 765, 31 | yes |
| 31-32 | measured native gen speed 1750 / 1714 tok/s | same | 1750 / 1714 | yes |
| 33-34 | body divergence baseline 75 runs, 1906/3120 = 61.1%; fix 70 runs, 1872/3160 = 59.2% | same | same | yes |
| 35 | DIVERGED_TRAJECTORY 0; request count match 120/120 per arm | same | diverged_trajectory False 240/240; request_count_match True 240/240 | yes |
| 36 | pacing error max 0.80% / 3.46% | same | 0.796 / 3.455 | yes |
| 37 | rate-limit wait baseline native 120.4 s, 2 x HTTP 429; fix 0 | same | 120.4 s, 2; 0, 0 | yes |
| 38-42 | paired wall, all levels: median diff / HL / exact Wilcoxon p (30: 1.93/10.96/0.404; 100: 0.52/0.32/0.824; 300: 0.19/-0.07/0.919; 1000: 0.35/0.14/0.882; native: 0.01/-2.54/0.477) | same | same (own exact midrank Wilcoxon, HL = median of Walsh averages) | yes |
| 43 | speedup HL on log ratio (0.955/0.978/0.989/0.976/1.025) | same | same | yes |
| 44 | LLM-request HL per pair -0.5 (0.0 at 1000) | same | same | yes |

IQR endpoints: baseline 100 (20.1-49.2 vs reported 20.2-49.1), baseline 30 upper (22.4 vs 22.3), fix 300 lower (35.5 vs 35.6), fix native lower (74.4 vs 74.5): Python statistics.quantiles exclusive method vs the pipeline's method; immaterial.

Sensitivity statements re-derived (without timed-out runs, largest bucket registered / pooled): baseline 100 gen/gen (65.9 / 59.6), baseline 300 gen/tool (39.3 / tool 46.7), fix 300 gen/gen (45.4 / 41.3 vs tool 37.9), baseline native ttft+rt/tool (57.7 / 64.3). All match section 1 of analysis.md.

### Raw-run spot checks (summary.json + buckets.csv vs run_records.csv)

| run dir | turns, requests, gen/ttft/tool s, wall, output tok, pass, timed out, n_diverged | match |
|---|---|---|
| baseline_live/mailman/rep2 | 87, 87, 17.01/62.63/105.07, 244.75, 28897, F, F | yes |
| fix_live/sqlite-db-truncate/rep3 | 29, 29, 4.16/15.66/24.05, 43.98, 7052, F, F | yes |
| fix_live/extract-elf/rep1 | 9, 9, 3.11/4.07/2.42, 9.65, 5500, T, F | yes |
| baseline_replay/extract-elf/300/rep1 | 8, 8, 15.37/3.76/2.27, 21.44, T, F, 0 | yes |
| fix_replay/db-wal-recovery/30/rep1 | 67, 66, 746.16/37.81/115.84, 900.10, F, T, 65 | yes |
| baseline_replay/pypi-server/1000/rep2 | 15, 15, 3.31/6.65/12.76, 22.79, T, F, 11 | yes |
| fix_replay/sqlite-with-gcov/30/rep1 | 12, 12, 72.19/7.47/382.59, 462.33, T, F, 7 | yes |
| baseline_replay/large-scale-text-editing/100/rep3 | 28, 28, 151.47/13.93/131.87, 297.41, F, F, 0 | yes |
| fix_replay/mailman/1000/rep2 (excluded) | pi_rc 0, buckets ok, verifier_rc 124 after 1800 s, reward null, exit 30 | consistent with exclusion reason |

## 3. Baseline vs fix (observed)

- Wall-clock: no paired difference at any level; HL native -2.54 s [-20.19, 3.21]; ratio HL 1.025 [0.836, 1.360].
- Mechanism: requests did not fall (780 -> 790, +1.3%); TTFT+rt fell 5.9 s (1.2% of the bucket, below falsifier 1's 1.5% threshold). Falsifier 1 of fix_selection.md section 8 is met by the request criterion, independent of uptake.
- Pass: 14 vs 12 of 30 (McNemar p 0.625).
- Time profile: the fix arm has a lower pooled tool share at every level (e.g. 30 tok/s 25.5% vs 35.9%) and higher generation share. These are different live conversations (different trajectories), so this is trajectory variance, not an effect of codemode.

## 4. Specific assessments

### (a) ~60% request-body divergence vs replay as speed-level measurement
Observed: 59-61% of replayed requests have a body hash differing from the recording; first divergence at a median 31% of the way into a run (IQR 13-49%). Divergence is task-dependent: 0% for large-scale-text-editing and modernize-scientific-stack; 87% (baseline mailman, sqlite-db-truncate), 98% (fix db-wal-recovery). Request counts match 240/240 and replay pass/fail equals the live result in 239/239 valid replays.
Evidence that it does not distort timing: per-run tool time at a paced level / live tool time (non-timed-out runs, live tool >= 0.5 s): diverged runs median 0.999 (p10-p90 0.85-1.16, n=120); non-diverged runs 1.044 (0.92-1.16, n=79). Divergent runs are no less stable than non-divergent ones, so divergence is mostly benign content drift (timestamps, paths, ordering) for timing purposes.
Interpretation: compatible with using replay as a speed-level measurement of the four buckets, because (i) generation and TTFT are replayed from the recording by design (TTFT sum per arm is constant to 0.6% across levels), and (ii) tool time is re-executed and stays within about +/-15% of live. Caveats: open-loop replay means the model's recorded actions are issued against a possibly different tool output; this is a simulation of "the same trajectory at speed R", not of an agent at speed R. Disclosure issue: run_protocol.md section 3 ("Divergence") defines `diverged=true` as request count OR tool-result content differs, and each run's summary.json carries `diverged: true` for these runs. analysis.md reports "DIVERGED_TRAJECTORY 0", a narrower flag not in the protocol. The numbers are honest (both are reported) but the rename must be stated as a definitional deviation (F1).

### (b) Registered median-per-turn vs pooled time share
Both statistics are computed correctly and the disagreement is real. It is driven by censoring: the 5 timed-out recordings (2 of 10 tasks) hold 72-82% of all bucket time and 84-89% of all tool time at >= 300 tok/s. Without them, pooled tool share at native falls from 90.5% to 64.3% (baseline), and TTFT+rt rises from 7.4% to 28.0%. SC-001b is robust: non-gen > 50% on both statistics, with and without censored runs, at 300/1000/native for the baseline (registered without censored 60.7/83.8/89.6). Consequence that analysis.md does not draw: the registered statistic chose a bucket (TTFT+rt) worth 7.4% of pooled native time (28% without censored runs). Even the fix's own ceiling (93% of the bucket) bounded the attainable wall-clock saving at roughly 7% (about 26% without censored runs); the 20.1% lower bound corresponds to about 1.5% of wall time (F3).

### (c) "No detectable effect" for codemode
Correct as a statistical statement; framed adequately ("not evidence of equivalence" is in the caveats). But two framing gaps:
1. Power: SD of the native paired log wall ratio is 0.96; with n=30, the minimum detectable ratio at 80% power, alpha 0.05, is about exp(2.8 x 0.96 / sqrt 30) = 1.6x. The plausible effect (section b) is at most ~7%. The test was structurally unable to detect the hypothesized effect; the reported CI (0.84 to 1.36) is the informative quantity.
   > **Superseded 2026-12-01 (R3-M1/R3-m4; original kept).** The 1.6x figure (power_ceiling.json native.all.mde.per_pair_log_ratio.mde_speedup_z = 1.6331308975599697; aggregate mde_speedup_z = 2.9023464559030527) belongs to a normal-approximation mean-difference test whose SD (sd_paired_diff_s = 284.1313446843754 s) is driven by the two one-sided timeout pairs; it is not a property of the reported Wilcoxon/HL test, and "structurally unable to detect" is withdrawn. Corrected statement: the reported test (exact two-sided Wilcoxon/HL on per-pair paired differences) is not the mean-difference test behind the earlier minimum-detectable-ratio figures. Per power_ceiling.json (native, all 30 pairs): the HL speedup interval [0.836, 1.360] lies below the per-pair ceiling pseudo-medians 1.667 / 1.584 / 1.442 (whole bucket / uniform U / per-run chain C), and the per-pair residual form excludes each (one-sided p 0.0064 / 0.0124 / 0.015). Bootstrap power of the reported test on log ratios is 0.9095 at U and 0.8085 at C (0.605 and 0.593 on raw seconds), but 0.1175 at the uniform lower bound (0.0885 on seconds), so the null is informative about the ceiling and not about the lower bound (selection-time expected gain, per-pair pseudo-median about 1.08x, 1.3-2.5 s per pair). On raw seconds the interval for the saving [-3.2, 20.2] s contains the ceiling's typical saving (U pseudo-median 11.1 s), so a seconds-scale exclusion holds only in the per-pair residual form (U: -7.2 s [-14.6, -0.3], one-sided p 0.024). Source: `results/final/power_ceiling.md` / `power_ceiling.json` (results.native.all.reported_test).
2. Estimand: the comparison is intention-to-treat (codemode available), with 7/30 uptake (12 calls, 1.6% of top-level calls). It says nothing about codemode when used. The as-treated split (n=7) is observational and confounded by task (3 of 7 are sqlite-db-truncate, 2 are mailman). The mailman as-treated gains (106 s vs 245/152 s) must not be quoted as an effect.
The analysis sentence "Falsifier 1 ... is met: the model called codemode in 7/30 recordings" mixes the criterion (no request drop; TTFT saving 1.2% < 1.5%) with an explanation (low uptake); the criterion should be stated first (F4).
Also: RR-010 per-task speedups (e.g. extract-elf 2.72, mailman 2.30) are confounded with outcome: extract-elf fix passes 1/3 vs 3/3. Speedup should be shown only alongside pass, or restricted to pass-matched pairs (F5).

### (d) Censoring by timeouts
5/30 recordings per arm are right-censored (db-wal-recovery x3, large-scale-text-editing x2 baseline / rep1+rep3 fix): the set of censored pairs differs between arms (large-scale-text-editing rep2 vs rep3), so paired diffs for those tasks are ~0 by construction (900 vs 900 s) and drag the paired estimates toward 0. Censoring is also level-dependent: at 30 tok/s more of the fixed 900 s goes to generation, so tool time is cut harder (e.g. fix db-wal rep1 tool 115.8 s at 30 tok/s vs ~860 s grep live). This makes non-gen time speed-dependent for these runs and inflates the M1 RMSE (5.05% vs 0.48% without censored). Handling is adequate (sensitivities everywhere); the paper must lead with the non-censored numbers for pooled/time-weighted claims (F2).

### (e) Amdahl-style fit and crossover
- In paced replay, generation time = tokens / R by construction (pacing error <= 0.8% baseline) and TTFT is replayed verbatim (sum constant to 0.6% across levels). The turn-level model has 2 parameters per turn (a_k, c_k) fit to data generated by exactly that model plus re-executed tool time. Predicted vs "measured" crossover agreement (202.9 vs 204.7, -0.9%) is therefore near-tautological; it tests only the constancy of re-executed tool time.
- The "measured" crossover is itself a log-linear interpolation between 100 and 300 tok/s (full_analysis.py interp_cross), not an observation; with the levels 3x apart, the true crossover location within [100, 300] is model-dependent.
- Out-of-sample native prediction (89.6 vs 89.2 registered non-gen) is the only partly independent check (live generation and live tool times), and it is weak because native generation is already 10% of the median turn.
- The pooled M1 crossover (43.4 all runs vs 147.2 without censored) is dominated by censoring and should be reported from the non-censored subset.
Interpretation: fine as a descriptive summary ("crossover between 100 and 300 tok/s on the registered statistic; ~150 tok/s time-weighted without censored runs"); not acceptable as evidence that an Amdahl-style model is validated (F6).

### (f) Excluded fix run (fix/mailman/1000/rep2)
Exclusion reason verified: pi finished normally (pi_rc 0, 117.9 s, buckets valid, 73/73 requests), the verifier timed out at 1800 s (verifier.log shows apt-get package downloads), reward null, exit 30. The timing data are valid; only pass/fail is missing. Excluding it from timing is conservative but unnecessary. Including it (pass treated as missing) changes the 1000 tok/s paired HL from 0.14 to -0.35 s (Wilcoxon p 0.882 -> 0.903): no conclusion changes. It is one of the 7 codemode-using recordings, so the 1000 tok/s as-treated n drops to 6. Mailman fails at every other level for this recording, so pass is very likely 0. Suggest: report it in timing analyses with pass = NA, or state that its inclusion was checked and does not matter.

## 5. Interpretation risks and required framing (ids used in the return)

- **F1 divergence-definition deviation**: state that protocol "diverged" (content OR count) is true for 145/240 replays; the analysis uses a count-only flag. Cite the tool-time stability evidence above.
- **F2 censoring dominates pooled shares**: 5 censored recordings from 2 tasks hold 84-89% of tool time at >= 300 tok/s; lead time-weighted claims with the non-censored subset.
- **F3 selection-rule consequence**: the registered per-turn statistic selected a bucket worth ~7% of pooled time, so the maximum wall-clock gain available to the fix was small from the outset.
- **F4 codemode null is underpowered ITT**: MDE ~1.6x vs plausible <= 7%; uptake 7/30; falsifier met on the request criterion. Report CI, not "no effect".
  > **Superseded 2026-12-01 (R3-M1/R3-m4; original kept).** "Underpowered ITT ... MDE ~1.6x" is superseded: `results/final/power_ceiling.md` / `power_ceiling.json` (results.native.all.reported_test) shows power of the reported test 0.9095 (log, U) and 0.8085 (log, C) against the ceiling, 0.1175 against the lower bound; the 1.6x MDE describes a mean-difference test, not the reported one. "Report CI, not no effect" and the uptake/request-criterion points stand.
- **F5 RR-010 speedups confounded with pass**: show alongside pass, flag extract-elf.
- **F6 Amdahl agreement is by construction**: present as description; do not claim model validation.

Other validity notes (stated in analysis.md already, adequate): Rosetta emulation inflates tool time; OpenRouter hop is inside TTFT+rt and replayed into every level; paced levels are simulations; arms are different conversations (n=30 pairs, not independent across levels).

## 6. What the experiment establishes / does not establish

Establishes (observed, reproducible): for unmodified pi 1.7.0 + gpt-oss-120b on these 10 TB2 tasks, the median turn is dominated by non-generation time at >= 300 tok/s (59% at 300, 83% at 1000, 89% at native ~1750 tok/s), robust to statistic and censoring; TTFT+round trip is the largest per-turn bucket at >= 1000 tok/s, while time-weighted totals are dominated by a few long tool calls. Measurement integrity is high (bucket closure 300/300, Cerebras-only 60/60 live, pacing error <= 3.5%).

Does not establish: that codemode (or round-trip reduction) has no effect; any effect of codemode when actually used; a validated Amdahl model or a precisely located crossover; behaviour of a real closed-loop agent at paced speeds (replay is open-loop); generality beyond one model, one harness, 10 tasks, emulated amd64 tools.

Recommendation: APPROVE (with F1-F6 framing carried forward). A forced-uptake codemode arm would be the experiment needed to say anything about codemode itself; it is outside RP-004's one-fix scope.
