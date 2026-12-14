# Spec trace for RP-004 (RR/SC ids -> evidence)

Evidence paths are under /Users/tung491/orca/projects/fast_harness; JSON keys refer to results/final/results.json unless another file is named.

| id | tier | status | evidence |
|---|---|---|---|
| RR-001a | blocking | MET | spec_checks.RR001a_runs_with_required_events = 300/300 runs with turn_start/end, before_provider_request, after_provider_response, message_start/end, first/last token in timing.jsonl; tool events in 300/300 |
| RR-001b | blocking | MET | spec_checks.RR001b_runs_bucket_check_file_pass = 300/300; recomputed negatives 0, max sum err 0.0 ms; per turn: results/final/per_turn.csv |
| RR-002a | deferrable | MET | spec_checks.RR002a_models = ['openai/gpt-oss-120b'], RR002a_pins = ['{"only":["cerebras/fp16"],"allow_fallbacks":false}']; validity.<arm>.live.served_by_cerebras_only_runs = 30/30 and 30/30 |
| RR-002b | blocking | MET | experiments_note/tasks.json (frozen_before_any_measured_run true, seeded selection); experiments_note/run_protocol.md section 1; all 10 tasks present in results/final/cells_task_level.csv |
| RR-002c | blocking | MET | spec_checks.RR002c_baseline_codemode_cfg = ['disabled'], RR002c_baseline_codemode_calls = 0; stated deviations: skills list off (spec_checks.skills), OpenRouter route, active-time timeout |
| RR-003 | blocking | MET | n_runs per arm/level = {'baseline/30': 30, 'baseline/100': 30, 'baseline/300': 30, 'baseline/1000': 30, 'baseline/native': 30, 'fix/30': 30, 'fix/100': 30, 'fix/300': 30, 'fix/1000': 29, 'fix/native': 30}; pacing error max validity.<arm>.replay.pacing_err_pct_max; replay TTFT = recorded; tools re-executed (fresh container per run, run_records.csv) |
| RR-004a | deferrable | MET | levels.<arm>.<level>.e2e_wall_s_per_run (median, p95 n>=20, min/max) and registered/pooled shares with IQR/p95; per task: results/final/cells_task_level.csv (median, min-max over 3 repeats) |
| RR-004b | deferrable | MET | task_pass per run in results/final/run_records.csv (one replay run has no verifier reward: fix mailman/1000/rep2, excluded); paired_fix_vs_baseline.<level>.all_pairs.task_pass |
| RR-005 | deferrable | MET (pilot, direct route) | results/pilot/pilot_summary.json via spec_checks.SC002_pilot = {'bucket_check_pass': True, 'turns': 26, 'llm_requests': 25, 'input_tokens_uncached': 82205, 'output_tokens': 3518, 'task_pass': False}; pilot was on the superseded direct route with skills on (Amendment 1 c) |
| RR-006a | blocking | MET | results/fix_selection/fix_selection.md (registered statistic on the OpenRouter baseline: ttft_roundtrip 58.9% -> codemode); reproduced here: levels.baseline.native.registered_median_per_turn_share (self-test check vs results/baseline_native/profile.json) |
| RR-006b | blocking | MET | paired_fix_vs_baseline.<level>.all_pairs.wall_s (per-task wall-clock both arms: results/final/paired_pairs.csv, cells_task_level.csv) |
| RR-007 | deferrable | MET | amdahl.<arm>.<subset>.turn_level_model_registered_statistic.predicted_crossover_tok_s and .crossover_gen_equals_nongen.predicted_M1_tok_s |
| RR-008 | deferrable | MET (one cell at 2) | spec_checks.RR008_achieved_repeats = {'baseline/30': [3], 'baseline/100': [3], 'baseline/300': [3], 'baseline/1000': [3], 'baseline/native': [3], 'fix/30': [3], 'fix/100': [3], 'fix/300': [3], 'fix/1000': [2, 3], 'fix/native': [3]} (fix/1000/mailman has 2 after the excluded run) |
| RR-009 | deferrable | MET | spec_checks.RR009_runs_with_fields = 300/300 (pi version, model, date, pacing, rate-limit wait column); levels.<arm>.<level>.rate_limit_wait |
| RR-010 | deferrable | MET | results/final/cells_task_level.csv (turns, llm_requests, input/output tokens, spend_usd_sum, speedup_*_median_ratio_baseline_over_fix); analysis.md section 3 table |
| SC-001a | blocking | MET | all 10 tasks x 5 levels x baseline: n_runs baseline = [30, 30, 30, 30, 30]; RR-001a/b, RR-002a/b/c rows above |
| SC-001b | non-blocking | HOLDS (baseline) | levels.baseline.(300, 1000, native).sc001b.median_per_turn_nongen_share = 59.4/83.0/89.2% > 50%; thin at 300 (IQR crosses 50%, 6/10 tasks) |
| SC-002 | deferrable | MET | results/pilot/pilot_summary.json bucket_check_pass = True (26 turns) |
| SC-004 | deferrable | MET | paired_fix_vs_baseline.<level>.all_pairs.wall_s (median diff, sign-test CI, HL CI, Wilcoxon p) reported with its null sign |
| SC-005 | deferrable | MET | amdahl.<arm>.<subset>.turn_level_model_registered_statistic.{predicted,measured}_crossover_tok_s + discrepancy_pct; crossover_gen_equals_nongen and crossover_gen_stops_largest (predicted, measured, discrepancy) |
