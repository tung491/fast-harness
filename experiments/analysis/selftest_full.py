#!/usr/bin/env python3
"""Self-test for full_analysis.py: statistics helpers against brute force / known values, Amdahl fits on a
noise-free synthetic set, and cross-checks of results/final/results.json against independent files on disk.
Writes results/final/selftest_full_report.json. Exit 0 iff all checks pass. Stdlib only, no network."""
import csv, importlib.util, itertools, json, math, os, random, statistics, sys
sys.dont_write_bytecode = True
ROOT = '/Users/tung491/orca/projects/fast_harness'
OUT = ROOT + '/results/final'
spec = importlib.util.spec_from_file_location('fa', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'full_analysis.py'))
FA = importlib.util.module_from_spec(spec); spec.loader.exec_module(FA)
checks = []


def chk(name, ok, detail=''):
    checks.append({'check': name, 'pass': bool(ok), 'detail': str(detail)[:300]})


def brute_wilcoxon(d):
    d = [x for x in d if x != 0]; n = len(d)
    a = sorted(abs(x) for x in d)
    rank = {}
    for v in set(a):
        idx = [i + 1 for i, y in enumerate(a) if y == v]; rank[v] = sum(idx) / len(idx)
    r = [rank[abs(x)] for x in d]; tot = sum(r)
    t = sum(ri for ri, x in zip(r, d) if x > 0)
    cnt = 0
    for signs in itertools.product((0, 1), repeat=n):
        s = sum(ri for ri, g in zip(r, signs) if g)
        if abs(s - tot / 2) >= abs(t - tot / 2) - 1e-9:
            cnt += 1
    return cnt / 2 ** n


# 1 statistics helpers
chk('wilcoxon all-positive n=5 p=2/32', abs(FA.wilcoxon_exact([1, 2, 3, 4, 5])['p'] - 0.0625) < 1e-12)
rng = random.Random(7)
ok = True
for _ in range(40):
    n = rng.randint(3, 11)
    d = [rng.choice([-3, -2, -1, 0, 1, 1, 2, 2, 3, 4]) * rng.choice([1, 1, 0.5]) for _ in range(n)]
    if all(x == 0 for x in d):
        continue
    if abs(FA.wilcoxon_exact(d)['p'] - brute_wilcoxon(d)) > 1e-12:
        ok = False
chk('wilcoxon exact (ties, zeros) == brute-force enumeration, 40 random vectors', ok)
ci = FA.sign_ci(list(range(1, 31)))
chk('sign CI n=30 uses order stats 10 and 21 (conf 0.9572)', ci['lo'] == 10 and ci['hi'] == 21 and abs(ci['achieved_conf'] - 0.95723) < 1e-4, ci)
hl = FA.hodges_lehmann(list(range(1, 11)))
w = sorted((a + b) / 2 for i, a in enumerate(range(1, 11)) for b in list(range(1, 11))[i:])
chk('HL n=10: CI = Walsh[8], Walsh[M-9] (critical value 8)', hl['lo'] == w[8] and hl['hi'] == w[len(w) - 9] and hl['est'] == 5.5, hl)
chk('McNemar exact b=3,c=1 p=0.625', abs(FA.mcnemar_exact(3, 1) - 0.625) < 1e-12)

# 2 Amdahl on noise-free synthetic rows: gen = W/s, nongen constant -> crossover W/C exactly
W, C = 6000.0, 40.0
rows, turns = [], []
for task in ('t1', 't2'):
    for rep in ('rep1', 'rep2'):
        for L in FA.LEVELS:
            s = 2000.0 if L == 'native' else float(L)
            gen = W / s
            rows.append({'arm': 'baseline', 'level': L, 'task_id': task, 'rep': rep, 'excluded': False, 'agent_timed_out': False,
                         'generation_s': gen, 'ttft_roundtrip_s': 10.0, 'tool_execution_s': 29.9, 'harness_overhead_s': 0.1,
                         'output_tokens_ok_turns': W, 'nongen_s': C, 'bucket_sum_s': gen + C})
            for k in range(4):
                g = gen * 1000 / 4; ng = C * 1000 / 4
                turns.append({'arm': 'baseline', 'level': L, 'task_id': task, 'rep': rep, 'turn': k, 'turn_net_ms': g + ng,
                              'generation_ms': g, 'ttft_roundtrip_ms': 10000 / 4, 'tool_execution_ms': 29900 / 4, 'harness_overhead_ms': 100 / 4,
                              'output_tokens': W / 4, 'share_generation': g / (g + ng), 'share_ttft_roundtrip': 2500 / (g + ng),
                              'share_tool_execution': 7475 / (g + ng), 'share_harness_overhead': 25 / (g + ng), 'share_nongen': ng / (g + ng)})
am = FA.amdahl(rows, turns, 'baseline', 'synthetic', lambda r: True)
ce = am['crossover_gen_equals_nongen']
chk('synthetic M1 predicted crossover == W/C', abs(ce['predicted_M1_tok_s'] - W / C) / (W / C) < 1e-9, ce['predicted_M1_tok_s'])
chk('synthetic measured (pooled, log-log) crossover == W/C', abs(ce['measured_pooled_tok_s'] - W / C) / (W / C) < 1e-6, ce['measured_pooled_tok_s'])
tl = am['turn_level_model_registered_statistic']
chk('synthetic turn-level predicted crossover == W/C', abs(tl['predicted_crossover_tok_s'] - W / C) / (W / C) < 1e-6, tl['predicted_crossover_tok_s'])
chk('synthetic gen-stops-largest predicted == W/29.9', abs(am['crossover_gen_stops_largest']['predicted_M1_tok_s'] - W / 29.9) < 1e-6)
chk('synthetic fit residual ~0', am['M1_bucket_fit']['total_fit_rmse_pct'] < 1e-9)

# 3 cross-checks of the real output against independent files
R = json.load(open(OUT + '/results.json'))
rr = list(csv.DictReader(open(OUT + '/run_records.csv')))
chk('run_records has 300 rows (2 arms x (30 live + 120 replay))', len(rr) == 300, len(rr))
chk('no superseded/_invalid path read', all('superseded' not in r['run_dir'] and '_invalid' not in r['run_dir'] for r in rr))
chk('every run_dir exists', all(os.path.isdir(r['run_dir']) for r in rr))
exc = [r for r in rr if r['excluded'] == 'True']
chk('exactly one excluded run (fix mailman/1000/rep2, HARNESS_EXIT_30)', len(exc) == 1 and exc[0]['run_dir'].endswith('fix_replay/mailman/1000/rep2'), [e['run_dir'] for e in exc])
for arm in ('baseline', 'fix'):
    st = json.load(open(f'{ROOT}/results/{arm}_replay/status.json'))
    chk(f'{arm}: replay valid count == status.json runs_valid', R['validity'][arm]['replay']['n_valid'] == st['runs_valid'])
    chk(f'{arm}: runs with body divergence == status.json', R['validity'][arm]['replay']['runs_with_body_divergence'] == st['runs_with_body_divergence'])
    ls = json.load(open(f'{ROOT}/results/{arm}_live/status.json'))
    chk(f'{arm}: live spend == status cost_usd_usage_sum (+-0.001)', abs(R['validity'][arm]['live']['spend_usd_proxy_sum'] - ls['cost_usd_usage_sum']) < 1e-3)
    passes = sum(1 for r in ls['runs'].values() if r['task_pass'])
    chk(f'{arm}: native pass count == live status.json', R['levels'][arm]['native']['pass_count'] == passes, passes)
lsf = json.load(open(f'{ROOT}/results/fix_live/status.json'))
chk('fix codemode calls == fix_live status codemode_calls_total', R['codemode_uptake']['native']['codemode_calls'] == lsf['codemode_calls_total'])
chk('fix nested calls == fix_live status nested_tool_calls_total', R['codemode_uptake']['native']['nested_tool_calls'] == lsf['nested_tool_calls_total'])
prof = json.load(open(ROOT + '/results/baseline_native/profile.json'))['all_runs']
reg = R['levels']['baseline']['native']['registered_median_per_turn_share']
chk('baseline native registered shares == results/baseline_native/profile.json', all(abs(reg[b]['median'] - prof['median_turn_share'][b]) < 1e-9 for b in FA.B))
chk('baseline native pooled shares == profile.json', all(abs(R['levels']['baseline']['native']['pooled_time_share'][b] - prof['pooled_share'][b]) < 1e-9 for b in FA.B))
chk('baseline native turn count == profile.json', R['levels']['baseline']['native']['n_turns'] == prof['n_turns_ok'])
chk('bucket integrity: 0 negative, max sum err <= 1 ms', R['spec_checks']['RR001b_negative_buckets_total'] == 0 and R['spec_checks']['RR001b_max_abs_sum_err_ms'] <= 1.0)
rep = {'selftest_pass': all(c['pass'] for c in checks), 'n_checks': len(checks), 'n_failed': sum(1 for c in checks if not c['pass']), 'checks': checks}
json.dump(rep, open(OUT + '/selftest_full_report.json', 'w'), indent=1)
print(json.dumps({k: rep[k] for k in ('selftest_pass', 'n_checks', 'n_failed')}))
sys.exit(0 if rep['selftest_pass'] else 1)
