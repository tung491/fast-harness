#!/usr/bin/env python3
"""RP-004 full analysis over both arms (baseline, fix=codemode) and five speed levels
(native live OpenRouter->Cerebras + paced replay 30/100/300/1000 tok/s).

Read-only over run data. Stdlib only. No network, no API calls, never reads .env.
Inputs:  results/{arm}_live/status.json  -> experiments/runs/{arm}_live/<task>/rep<k>/
         results/{arm}_replay/status.json + records/ -> experiments/runs/{arm}_replay/<task>/<tps>/rep<k>/
Excluded by construction: anything under superseded_direct_cerebras/ or any _invalid/ dir (asserted).
Outputs (results/final/): results.json, run_records.csv, per_turn.csv, cells_task_level.csv, paired_pairs.csv,
         validity_task_level.csv, levels_curve.csv, amdahl_task_fits.csv, checkpoint/ (per-run jsonl)
Usage:   source experiments/env.sh; python3 -B experiments/analysis/full_analysis.py
"""
import csv, glob, importlib.util, json, math, os, re, statistics, sys
sys.dont_write_bytecode = True
ROOT = '/Users/tung491/orca/projects/fast_harness'
OUT = ROOT + '/results/final'
ARMS = ('baseline', 'fix')
PACED = ('30', '100', '300', '1000')
LEVELS = PACED + ('native',)
B = ('generation', 'ttft_roundtrip', 'tool_execution', 'harness_overhead')
NONGEN = B[1:]
REQ_EVENTS = ('turn_start', 'turn_end', 'before_provider_request', 'after_provider_response',
              'message_start', 'message_end', 'first_token', 'last_token')
TOOL_EVENTS = ('tool_execution_start', 'tool_execution_end')

_spec = importlib.util.spec_from_file_location('fh_analyze', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'analyze.py'))
AN = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(AN)


# ------------------------------------------------------------------ statistics (stdlib)
def pct(xs, q):
    return AN.percentile(xs, q)


def dist(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return {'n': 0}
    return {'n': len(xs), 'median': statistics.median(xs), 'p25': pct(xs, .25), 'p75': pct(xs, .75),
            'iqr': pct(xs, .75) - pct(xs, .25), 'p95': pct(xs, .95) if len(xs) >= 20 else None,
            'min': min(xs), 'max': max(xs), 'mean': statistics.mean(xs)}


def binom_cdf(k, n):
    return sum(math.comb(n, i) for i in range(0, k + 1)) / 2 ** n


def sign_ci(xs, conf=0.95):
    """Distribution-free CI for the median from order statistics (sign-test inversion)."""
    xs = sorted(xs); n = len(xs); a = 1 - conf
    best = None
    for k in range(1, n // 2 + 1):
        if 2 * binom_cdf(k - 1, n) <= a:
            best = k
    if best is None:
        return {'lo': None, 'hi': None, 'achieved_conf': None, 'note': 'n too small for this confidence'}
    return {'lo': xs[best - 1], 'hi': xs[n - best], 'achieved_conf': 1 - 2 * binom_cdf(best - 1, n)}


def sign_test_p(xs):
    pos = sum(1 for x in xs if x > 0); neg = sum(1 for x in xs if x < 0); n = pos + neg
    if n == 0:
        return None
    return min(1.0, 2 * binom_cdf(min(pos, neg), n))


def wilcoxon_exact(xs):
    """Two-sided Wilcoxon signed-rank, zeros dropped, midranks for ties, exact permutation
    distribution over doubled midranks (valid with ties)."""
    d = [x for x in xs if x != 0]
    n = len(d)
    if n == 0:
        return {'n_nonzero': 0, 'p': None}
    order = sorted(range(n), key=lambda i: abs(d[i]))
    r2 = [0] * n; i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(d[order[j + 1]]) == abs(d[order[i]]):
            j += 1
        for k in range(i, j + 1):
            r2[order[k]] = i + j + 2  # doubled midrank
        i = j + 1
    tot = sum(r2)
    cnt = {0: 1}
    for r in r2:
        nxt = dict(cnt)
        for s, c in cnt.items():
            nxt[s + r] = nxt.get(s + r, 0) + c
        cnt = nxt
    tplus = sum(r for r, x in zip(r2, d) if x > 0)
    dev = abs(tplus - tot / 2)
    p = sum(c for s, c in cnt.items() if abs(s - tot / 2) >= dev - 1e-9) / 2 ** n
    return {'n_nonzero': n, 'W_plus': tplus / 2, 'p': min(1.0, p)}


def hodges_lehmann(xs, conf=0.95):
    """HL estimate (median of Walsh averages) with exact no-tie Wilcoxon CI."""
    n = len(xs)
    if n == 0:
        return {'est': None}
    w = sorted((xs[i] + xs[j]) / 2 for i in range(n) for j in range(i, n))
    est = statistics.median(w)
    M = len(w)
    cnt = [0] * (M + 1); cnt[0] = 1
    for r in range(1, n + 1):
        for s in range(M, r - 1, -1):
            cnt[s] += cnt[s - r]
    tot = 2 ** n; cum = 0; C = -1
    for s in range(M + 1):
        cum += cnt[s]
        if cum / tot <= (1 - conf) / 2:
            C = s
        else:
            break
    if C < 0:
        return {'est': est, 'lo': None, 'hi': None, 'note': 'n too small for this confidence'}
    achieved = 1 - 2 * sum(cnt[:C + 1]) / tot
    return {'est': est, 'lo': w[C], 'hi': w[M - C - 1], 'achieved_conf': achieved}


def mcnemar_exact(b, c):
    n = b + c
    return None if n == 0 else min(1.0, 2 * binom_cdf(min(b, c), n))


# ------------------------------------------------------------------ loading
def jl(p):
    out = []
    if os.path.isfile(p):
        for l in open(p, errors='replace'):
            l = l.strip()
            if l:
                try:
                    out.append(json.loads(l))
                except ValueError:
                    pass
    return out


def rj(p):
    try:
        return json.load(open(p))
    except FileNotFoundError:
        return None


def guard(d):
    if 'superseded_direct_cerebras' in d or '/_invalid' in d or '/_interrupted' in d:
        raise SystemExit('refusing excluded path ' + d)


def load_run(arm, level, task, rep, d, status_entry, record):
    guard(d)
    meta = rj(d + '/meta.json') or {}
    summ = rj(d + '/summary.json') or {}
    sb = rj(d + '/summary_buckets.json') or {}
    tp = rj(d + '/timeout_policy.json') or {}
    bc = rj(d + '/bucket_check.json') or {}
    turns = list(csv.DictReader(open(d + '/buckets.csv')))
    ev = jl(d + '/timing.jsonl')
    types = set(e.get('type') for e in ev)
    cm = sum(1 for e in ev if e.get('type') == 'tool_execution_start' and e.get('toolName') == 'codemode')
    nested = sum(1 for e in ev if e.get('type') == 'tool_execution_start' and '/' in str(e.get('toolCallId', '')))
    tool_calls_top = sum(1 for e in ev if e.get('type') == 'tool_execution_start' and '/' not in str(e.get('toolCallId', '')))
    ok = [t for t in turns if t['rate_limited'] != 'True']
    # recomputed bucket integrity over every turn
    neg = 0; sumerr = 0.0
    for t in turns:
        bs = [float(t[b + '_ms']) for b in B]
        neg += sum(1 for x in bs if x < -1e-6)
        sumerr = max(sumerr, abs(sum(bs) - float(t['turn_net_ms'])), abs(float(t['turn_net_ms']) + float(t['rate_limit_wait_ms']) - float(t['turn_wall_ms'])))
    tot = {b: sum(float(t[b + '_ms']) for t in ok) / 1000 for b in B}
    net = sum(tot.values())
    out_tok_ok = sum(int(t['output_tokens'] or 0) for t in ok)
    span = sb.get('agent_span_ms', (summ.get('agent_span_s') or 0) * 1000) / 1000
    rlw = (sb.get('rate_limit_wait_ms') or 0) / 1000
    px = jl(d + '/proxy.jsonl')
    row = {'arm': arm, 'level': level, 'task_id': task, 'rep': rep, 'mode': 'live' if level == 'native' else 'replay',
           'run_dir': d, 'pi_version': meta.get('pi_version'), 'model': meta.get('model'), 'route': meta.get('route'),
           'provider_pin': json.dumps(meta.get('openrouter_provider_pin'), separators=(',', ':')),
           'codemode_cfg': (meta.get('codemode') or '').split(' ')[0], 'skills': (meta.get('skills') or '').split(' ')[0],
           'pacing': meta.get('pacing'), 'replay_tps': meta.get('replay_tps'), 'replay_ttft': meta.get('replay_ttft'),
           'recording_dir': meta.get('recording_dir'), 'timeout_policy': meta.get('timeout_policy'),
           'image_arch': meta.get('image_arch'), 'host_arch': meta.get('host_arch'), 'date_utc': meta.get('date_utc'),
           'task_pass': summ.get('task_pass'), 'verifier_reward': summ.get('verifier_reward'),
           'agent_timed_out': bool(summ.get('agent_timed_out')), 'timeout_limit_s': tp.get('limit_s'),
           'wall_s': span, 'rate_limit_wait_s': rlw, 'active_s': span - rlw,
           'wall_s_pi_process': summ.get('wall_s_pi_process'), 'between_turn_gap_s': (sb.get('between_turn_gap_ms') or 0) / 1000,
           'turns': len(turns), 'ok_turns': len(ok), 'rl_turns': len(turns) - len(ok),
           'llm_requests': summ.get('llm_requests'), 'tool_calls_top_level': tool_calls_top,
           'codemode_calls': cm, 'nested_tool_calls': nested,
           'input_tokens': summ.get('input_tokens'), 'cache_read_tokens': sum(int(t['cache_read_tokens'] or 0) for t in turns),
           'output_tokens': summ.get('output_tokens'), 'output_tokens_ok_turns': out_tok_ok,
           'pi_cost_usd_from_usage': summ.get('api_spend_usd'),
           **{b + '_s': tot[b] for b in B}, 'bucket_sum_s': net, 'nongen_s': net - tot['generation'],
           **{'pooled_share_' + b: (tot[b] / net if net > 0 else None) for b in B},
           'pooled_share_nongen': ((net - tot['generation']) / net if net > 0 else None),
           'measured_gen_tok_s': (out_tok_ok / tot['generation'] if tot['generation'] > 0 else None),
           'bucket_check_pass_file': bc.get('bucket_check_pass'), 'bucket_neg_count': neg, 'bucket_max_sum_err_ms': sumerr,
           'events_required_present': all(t in types for t in REQ_EVENTS),
           'tool_events_present': all(t in types for t in TOOL_EVENTS),
           'excluded': False, 'exclusion_reason': ''}
    for k in ('pi_version', 'model', 'date_utc'):
        pass
    row['rr009_fields_ok'] = bool(meta.get('pi_version') and meta.get('model') and meta.get('date_utc') and meta.get('pacing')
                                  and (level == 'native' or meta.get('replay_tps')) and 'rate_limit_wait_ms' in turns[0] if turns else False)
    if level == 'native':
        ok200 = [p for p in px if p.get('status') == 200]
        bad = [p['n'] for p in ok200 if set(p.get('providers') or []) != {'Cerebras'} or p.get('provider_ok') is not True]
        sse = {}
        for f in glob.glob(d + '/recording/*.sse'):
            for m in re.findall(r'"provider":"([^"]*)"', open(f, errors='replace').read()):
                sse[m] = sse.get(m, 0) + 1
        pc = rj(d + '/provider_check.json') or {}
        row.update({'proxy_responses': len(px), 'proxy_200': len(ok200), 'proxy_non200': len(px) - len(ok200),
                    'proxy_429': sum(1 for p in px if p.get('status') == 429),
                    'proxy_200_not_cerebras': len(bad), 'sse_chunks_provider_cerebras': sse.get('Cerebras', 0),
                    'sse_chunks_provider_other': sum(v for k, v in sse.items() if k != 'Cerebras'),
                    'provider_check_pin_ok': pc.get('pin_ok'), 'status_provider_pin_ok': status_entry.get('provider_pin_ok'),
                    'served_by_cerebras_only': (len(bad) == 0 and set(sse) == {'Cerebras'} and pc.get('pin_ok') is True
                                                and status_entry.get('provider_pin_ok') is True),
                    'spend_usd': sum(p.get('cost_usd') or 0 for p in px),
                    'proxy_ttft_ms_median': statistics.median([p['ttft_ms'] for p in ok200 if p.get('ttft_ms') is not None]) if ok200 else None,
                    'proxy_added_ttft_path_ms_median': statistics.median([p['added_latency_ms']['ttft_path'] for p in ok200 if p.get('added_latency_ms')]) if ok200 else None,
                    'state': status_entry.get('state'), 'invalid_attempts': len(status_entry.get('invalid_attempts') or []),
                    'sleep_attempts': len(status_entry.get('sleep_attempts') or []), 'valid': status_entry.get('state') == 'valid'})
    else:
        rec = record or {}
        pac = rec.get('pacing') or {}
        rq = rec.get('requests') or {}
        div = rec.get('request_body_divergence') or {}
        row.update({'spend_usd': 0.0, 'valid': bool(status_entry.get('valid')), 'flags': ';'.join(status_entry.get('flags') or []),
                    'exit_code': status_entry.get('exit_code'),
                    'served_tps': pac.get('served_tps_token_weighted'), 'pacing_err_pct': pac.get('pacing_err_pct'),
                    'ttft_served_minus_target_ms_median': (rec.get('ttft_served_minus_target_ms') or {}).get('median'),
                    'replay_requests': rq.get('replay'), 'recorded_requests': rq.get('recorded'), 'request_count_match': rq.get('match'),
                    'n_exhausted': rq.get('n_exhausted'), 'n_body_diverged': div.get('n_diverged'),
                    'first_divergent_index': div.get('first_divergent_index'),
                    'diverged_trajectory': 'DIVERGED_TRAJECTORY' in (status_entry.get('flags') or []),
                    'host_sleep_checked': rec.get('host_sleep_checked'), 'n_host_sleep_events': rec.get('n_host_sleep_events'),
                    'proxy_all_replay_mode': all(p.get('mode') == 'replay' for p in px) and len(px) > 0,
                    'driver_wall_s': rec.get('driver_wall_s')})
        if not row['valid']:
            row['excluded'] = True
            row['exclusion_reason'] = 'driver valid=false, flags=' + row['flags'] + (
                ' (pi agent finished; verifier hit its timeout, no reward.txt, run_task.sh exit 30)' if 'HARNESS_EXIT_30' in row['flags'] else '')
    if level == 'native' and not row['valid']:
        row['excluded'] = True; row['exclusion_reason'] = 'live state=' + str(row['state'])
    if level == 'native' and not row['served_by_cerebras_only']:
        row['excluded'] = True; row['exclusion_reason'] += '; not served by Cerebras only (RR-002a)'
    pt = []
    for t in ok:
        n = float(t['turn_net_ms'])
        pt.append({'arm': arm, 'level': level, 'task_id': task, 'rep': rep, 'turn': int(t['turn']), 'turn_net_ms': n,
                   'n_requests': int(t['n_requests']), 'n_tools': int(t['n_tools']), 'tool_names': t['tool_names'],
                   'output_tokens': int(t['output_tokens'] or 0), 'timed_out_run': row['agent_timed_out'],
                   **{b + '_ms': float(t[b + '_ms']) for b in B},
                   **{'share_' + b: (float(t[b + '_ms']) / n if n > 0 else None) for b in B},
                   'share_nongen': ((n - float(t['generation_ms'])) / n if n > 0 else None)})
    return row, pt


def enumerate_runs():
    items = []
    for arm in ARMS:
        st = rj(f'{ROOT}/results/{arm}_live/status.json')
        for key, e in sorted(st['runs'].items()):
            task, rep = key.split('/')
            items.append((arm, 'native', task, rep, e['run_dir'], e, None))
        st = rj(f'{ROOT}/results/{arm}_replay/status.json')
        for key, e in sorted(st['cells'].items()):
            task, tps, rep = key.split('/')
            rec = rj(f'{ROOT}/results/{arm}_replay/records/{task}__{tps}__{rep}.json')
            items.append((arm, tps, task, rep, e['run_dir'], e, rec))
    return items


# ------------------------------------------------------------------ aggregation
def level_stats(rows, turns):
    inc = [r for r in rows if not r['excluded']]
    it = [t for t in turns if (t['arm'], t['level'], t['task_id'], t['rep']) in {(r['arm'], r['level'], r['task_id'], r['rep']) for r in inc}]
    tot = {b: sum(r[b + '_s'] for r in inc) for b in B}; net = sum(tot.values())
    reg = {b: dist([t['share_' + b] for t in it]) for b in B}
    reg['nongen'] = dist([t['share_nongen'] for t in it])
    pooled = {b: (tot[b] / net if net else None) for b in B}
    pooled['nongen'] = (net - tot['generation']) / net if net else None
    runsh = {b: dist([r['pooled_share_' + b] for r in inc]) for b in B}
    largest_reg = max(B, key=lambda b: reg[b]['median'] if reg[b]['n'] else -1)
    largest_pool = max(B, key=lambda b: pooled[b] or -1)
    largest_ng_reg = max(NONGEN, key=lambda b: reg[b]['median'] if reg[b]['n'] else -1)
    largest_ng_pool = max(NONGEN, key=lambda b: pooled[b] or -1)
    gen_tok = sum(t['output_tokens'] for t in it)
    span = sum(r['wall_s'] for r in inc)
    tw = [t['turn_net_ms'] for t in it]
    return {'n_runs': len(inc), 'n_runs_timed_out': sum(1 for r in inc if r['agent_timed_out']),
            'n_turns': len(it), 'n_rate_limited_turns': sum(r['rl_turns'] for r in inc),
            'n_tasks': len({r['task_id'] for r in inc}),
            'registered_median_per_turn_share': reg, 'pooled_time_share': pooled, 'pooled_time_s': tot,
            'per_run_pooled_share_spread': runsh,
            'largest_bucket': {'registered_median_per_turn_share': largest_reg, 'pooled_time_share': largest_pool},
            'largest_nongen_bucket': {'registered_median_per_turn_share': largest_ng_reg, 'pooled_time_share': largest_ng_pool},
            'turn_net_ms': dist(tw),
            'median_turn_gen_ms': statistics.median([t['generation_ms'] for t in it]) if it else None,
            'rate_limit_wait': {'total_s': sum(r['rate_limit_wait_s'] for r in inc),
                                'pct_of_summed_agent_span': (100 * sum(r['rate_limit_wait_s'] for r in inc) / span) if span else None,
                                'runs_with_wait': sum(1 for r in inc if r['rate_limit_wait_s'] > 0)},
            'e2e_wall_s_per_run': dist([r['wall_s'] for r in inc]),
            'e2e_active_s_per_run': dist([r['active_s'] for r in inc]),
            'pass_count': sum(1 for r in inc if r['task_pass'] is True),
            'measured_gen_tok_s_pooled': (gen_tok / tot['generation']) if tot['generation'] else None,
            'measured_gen_tok_s_per_run': dist([r['measured_gen_tok_s'] for r in inc])}


def pairs_for(rows, level):
    base = {(r['task_id'], r['rep']): r for r in rows if r['arm'] == 'baseline' and r['level'] == level}
    fix = {(r['task_id'], r['rep']): r for r in rows if r['arm'] == 'fix' and r['level'] == level}
    return [(k, base[k], fix[k]) for k in sorted(set(base) & set(fix))]


PAIR_METRICS = (('wall_s', 'agent span (s), incl. rate-limit wait'), ('active_s', 'agent span minus rate-limit wait (s)'),
                ('ttft_roundtrip_s', 'TTFT+round-trip bucket (s)'), ('turns', 'turns'), ('llm_requests', 'LLM requests'),
                ('tool_execution_s', 'tool-execution bucket (s)'), ('generation_s', 'generation bucket (s)'))


def compare(pairs):
    out = {'n_pairs': len(pairs)}
    for m, desc in PAIR_METRICS:
        d = [f[m] - b[m] for _, b, f in pairs]
        if not d:
            continue
        o = {'desc': desc, 'diff_fix_minus_baseline': dist(d), 'median_diff_sign_ci95': sign_ci(d),
             'hodges_lehmann': hodges_lehmann(d), 'wilcoxon_signed_rank': wilcoxon_exact(d), 'sign_test_p': sign_test_p(d),
             'n_fix_lower': sum(1 for x in d if x < 0), 'n_fix_higher': sum(1 for x in d if x > 0), 'n_tie': sum(1 for x in d if x == 0),
             'sum_baseline': sum(b[m] for _, b, f in pairs), 'sum_fix': sum(f[m] for _, b, f in pairs)}
        lr = [math.log(b[m] / f[m]) for _, b, f in pairs if b[m] and f[m] and b[m] > 0 and f[m] > 0]
        if lr:
            hl = hodges_lehmann(lr)
            o['speedup_baseline_over_fix'] = {'n': len(lr), 'median_ratio': math.exp(statistics.median(lr)),
                                              'hl_ratio': math.exp(hl['est']),
                                              'hl_ratio_ci95': [math.exp(hl['lo']) if hl.get('lo') is not None else None,
                                                                math.exp(hl['hi']) if hl.get('hi') is not None else None],
                                              'wilcoxon_p_log_ratio': wilcoxon_exact(lr)['p'],
                                              'ratio_of_sums': (o['sum_baseline'] / o['sum_fix']) if o['sum_fix'] else None}
        out[m] = o
    bp = sum(1 for _, b, f in pairs if b['task_pass'] is True); fp = sum(1 for _, b, f in pairs if f['task_pass'] is True)
    b01 = sum(1 for _, b, f in pairs if b['task_pass'] is True and f['task_pass'] is not True)
    b10 = sum(1 for _, b, f in pairs if b['task_pass'] is not True and f['task_pass'] is True)
    out['task_pass'] = {'baseline_pass': bp, 'fix_pass': fp, 'baseline_rate': bp / len(pairs) if pairs else None,
                        'fix_rate': fp / len(pairs) if pairs else None, 'baseline_only_pass': b01, 'fix_only_pass': b10,
                        'mcnemar_exact_p': mcnemar_exact(b01, b10)}
    return out


def interp_cross(points, key):
    """points: list of (speed, value) ascending speed; find where value-1 changes sign (log-log on ratio)."""
    for (s0, v0), (s1, v1) in zip(points, points[1:]):
        if v0 > 0 and v1 > 0 and (v0 - 1) * (v1 - 1) <= 0 and v0 != v1:
            l0, l1 = math.log(s0), math.log(s1)
            return math.exp(l0 + (0 - math.log(v0)) * (l1 - l0) / (math.log(v1) - math.log(v0))), f'bracketed by {s0:.4g} and {s1:.4g} tok/s ({key})'
    if all(v < 1 for _, v in points):
        return None, f'absent in tested range: below {points[0][0]:.4g} tok/s ({key} < 1 at every tested speed)'
    if all(v > 1 for _, v in points):
        return None, f'absent in tested range: above {points[-1][0]:.4g} tok/s ({key} > 1 at every tested speed)'
    return None, 'non-monotone, not determinable'


def turn_model(rs, turns, arm):
    """Turn-level Amdahl model matching the registered statistic: per turn k (aligned across levels by
    task/rep/turn index), gen_k(s) = a_k/s (LS through origin over levels), nongen_k = mean over levels.
    Predicted median per-turn nongen share at s = median_k c_k/(a_k/s + c_k); crossover where it is 0.5."""
    keys = {(r['task_id'], r['rep'], r['level']) for r in rs}
    by = {}
    for t in turns:
        if t['arm'] == arm and (t['task_id'], t['rep'], t['level']) in keys:
            by.setdefault((t['task_id'], t['rep'], t['turn']), {})[t['level']] = t
    full = {k: v for k, v in by.items() if len(v) == len(LEVELS)}
    if not full:
        return None
    sp = {L: (float(L) if L != 'native' else None) for L in LEVELS}
    nat = [r for r in rs if r['level'] == 'native']
    sp['native'] = sum(r['output_tokens_ok_turns'] for r in nat) / sum(r['generation_s'] for r in nat)
    par = []; parb = []; par_paced = []
    for k, v in full.items():
        xs = [1 / sp[L] for L in LEVELS]
        a = sum(v[L]['generation_ms'] * x for L, x in zip(LEVELS, xs)) / sum(x * x for x in xs)
        c = statistics.mean(v[L]['turn_net_ms'] - v[L]['generation_ms'] for L in LEVELS)
        par.append((a, c))
        parb.append((a, {b: statistics.mean(v[L][b + '_ms'] for L in LEVELS) for b in NONGEN}))
        xp = [1 / sp[L] for L in PACED]
        ap = sum(v[L]['generation_ms'] * x for L, x in zip(PACED, xp)) / sum(x * x for x in xp)
        cp = statistics.mean(v[L]['turn_net_ms'] - v[L]['generation_ms'] for L in PACED)
        par_paced.append((ap, cp))

    def pred_bucket_gap(s):
        g = statistics.median([a / s / (a / s + sum(cb.values())) if (a / s + sum(cb.values())) > 0 else 0 for a, cb in parb])
        o = max(statistics.median([cb[b] / (a / s + sum(cb.values())) if (a / s + sum(cb.values())) > 0 else 0 for a, cb in parb]) for b in NONGEN)
        return g - o

    def solve(f, target_decreasing=True):
        lo, hi = 0.1, 1e6
        if (f(lo) > 0) != (f(hi) < 0):
            return None
        for _ in range(200):
            mid = math.sqrt(lo * hi)
            if f(mid) > 0:
                lo = mid
            else:
                hi = mid
        return math.sqrt(lo * hi)
    pred_lg = solve(pred_bucket_gap)
    oos_native = statistics.median([c / (a / sp['native'] + c) if (a / sp['native'] + c) > 0 else 1.0 for a, c in par_paced])

    def pred(s):
        return statistics.median([c / (a / s + c) if (a / s + c) > 0 else 1.0 for a, c in par])
    per = []
    for L in LEVELS:
        meas = statistics.median([v[L]['share_nongen'] for v in full.values() if v[L]['share_nongen'] is not None])
        p = pred(sp[L])
        per.append({'level': L, 'speed_tok_s': sp[L], 'measured_median_nongen_share': meas, 'predicted_median_nongen_share': p,
                    'err_pp': 100 * (p - meas)})
    lo, hi = 0.1, 1e6
    if pred(lo) > 0.5 or pred(hi) < 0.5:
        cross = None
    else:
        for _ in range(200):
            mid = math.sqrt(lo * hi)
            lo, hi = (mid, hi) if pred(mid) < 0.5 else (lo, mid)
        cross = math.sqrt(lo * hi)
    pts = sorted([(d['speed_tok_s'], (1 - d['measured_median_nongen_share']) / d['measured_median_nongen_share']) for d in per])
    mc, mst = interp_cross(pts, 'measured median per-turn gen/nongen odds on the aligned turn set')
    return {'n_turns_aligned_all_levels': len(full), 'n_turns_dropped_not_present_at_all_levels': len(by) - len(full),
            'per_level': per, 'rmse_pp': math.sqrt(statistics.mean([d['err_pp'] ** 2 for d in per])),
            'max_abs_err_pp': max(abs(d['err_pp']) for d in per),
            'predicted_crossover_tok_s': cross, 'measured_crossover_tok_s': mc, 'measured_status': mst,
            'discrepancy_pct': (100 * (cross - mc) / mc) if (cross and mc) else None,
            'fit_note': 'in-sample: 2 parameters per turn fitted on the same 5 levels; out_of_sample_native fits on paced levels only',
            'out_of_sample_native': {'pred_median_nongen_share': oos_native,
                                     'measured_median_nongen_share': next(d['measured_median_nongen_share'] for d in per if d['level'] == 'native')},
            'gen_stops_largest_predicted_tok_s': pred_lg}


def amdahl(rows, turns, arm, subset_name, keep):
    rs0 = [r for r in rows if r['arm'] == arm and not r['excluded'] and keep(r)]
    have = {}
    for r in rs0:
        have.setdefault((r['task_id'], r['rep']), set()).add(r['level'])
    bal = {k for k, v in have.items() if v == set(LEVELS)}
    dropped = sorted(f'{k[0]}/{k[1]}' for k in set(have) - bal)
    rs = [r for r in rs0 if (r['task_id'], r['rep']) in bal]
    lv = []
    for L in LEVELS:
        x = [r for r in rs if r['level'] == L]
        if not x:
            continue
        n = len(x)
        gen = sum(r['generation_s'] for r in x) / n
        comp = {b: sum(r[b + '_s'] for r in x) / n for b in NONGEN}
        tok = sum(r['output_tokens_ok_turns'] for r in x) / n
        speed = float(L) if L != 'native' else (sum(r['output_tokens_ok_turns'] for r in x) / sum(r['generation_s'] for r in x))
        keys = {(r['task_id'], r['rep'], r['level']) for r in x}
        tt = [t for t in turns if t['arm'] == arm and (t['task_id'], t['rep'], t['level']) in keys]
        reg = {b: statistics.median([t['share_' + b] for t in tt]) for b in B}
        reg_ng = statistics.median([t['share_nongen'] for t in tt])
        lv.append({'level': L, 'speed_tok_s': speed, 'speed_source': 'nominal pacing' if L != 'native' else 'measured pooled output_tokens/generation_s',
                   'n_runs': n, 'mean_output_tokens': tok, 'mean_gen_s': gen, **{'mean_' + b + '_s': comp[b] for b in NONGEN},
                   'mean_nongen_s': sum(comp.values()), 'mean_total_s': gen + sum(comp.values()),
                   'pooled_gen_over_nongen': gen / sum(comp.values()) if sum(comp.values()) else None,
                   **{'reg_median_turn_share_' + b: reg[b] for b in B}, 'reg_median_turn_share_nongen': reg_ng})
    lv.sort(key=lambda d: d['speed_tok_s'])
    if len(lv) < 2:
        return {'subset': subset_name, 'levels': lv, 'note': 'fewer than 2 levels'}
    xs = [1 / d['speed_tok_s'] for d in lv]
    # M1 (bucket-based, as analyze.py): gen = a/s through origin; nongen = b constant (mean over levels)
    a1 = sum(d['mean_gen_s'] * x for d, x in zip(lv, xs)) / sum(x * x for x in xs)
    b1 = statistics.mean(d['mean_nongen_s'] for d in lv)
    cb = {b: statistics.mean(d['mean_' + b + '_s'] for d in lv) for b in NONGEN}
    # M2 OLS on total time: T = a2/s + b2
    mx = statistics.mean(xs); my = statistics.mean(d['mean_total_s'] for d in lv)
    sxx = sum((x - mx) ** 2 for x in xs)
    a2 = sum((x - mx) * (d['mean_total_s'] - my) for d, x in zip(lv, xs)) / sxx; b2 = my - a2 * mx
    ss_tot = sum((d['mean_total_s'] - my) ** 2 for d in lv)
    res1 = [(a1 * x + b1) - d['mean_total_s'] for d, x in zip(lv, xs)]
    res2 = [(a2 * x + b2) - d['mean_total_s'] for d, x in zip(lv, xs)]
    for d, x, e1, e2 in zip(lv, xs, res1, res2):
        d['M1_pred_total_s'] = a1 * x + b1; d['M1_resid_pct'] = 100 * e1 / d['mean_total_s']
        d['M2_pred_total_s'] = a2 * x + b2; d['M2_resid_pct'] = 100 * e2 / d['mean_total_s']
        d['M1_pred_gen_s'] = a1 * x; d['M1_gen_resid_pct'] = 100 * (a1 * x - d['mean_gen_s']) / d['mean_gen_s'] if d['mean_gen_s'] else None
    # out-of-sample: fit M1 on paced levels only, predict native
    paced = [(d, x) for d, x in zip(lv, xs) if d['level'] != 'native']
    nat = [d for d in lv if d['level'] == 'native']
    oos = None
    if len(paced) >= 2 and nat:
        ap = sum(d['mean_gen_s'] * x for d, x in paced) / sum(x * x for _, x in paced)
        bp = statistics.mean(d['mean_nongen_s'] for d, _ in paced)
        nd = nat[0]; pred = ap / nd['speed_tok_s'] + bp
        oos = {'fit_on': 'paced levels 30-1000 only', 'a_tok': ap, 'b_s': bp, 'pred_native_total_s': pred,
               'meas_native_total_s': nd['mean_total_s'], 'err_pct': 100 * (pred - nd['mean_total_s']) / nd['mean_total_s'],
               'pred_native_gen_s': ap / nd['speed_tok_s'], 'meas_native_gen_s': nd['mean_gen_s'],
               'pred_crossover_tok_s': ap / bp if bp > 0 else None}
    meas_eq, meas_eq_status = interp_cross([(d['speed_tok_s'], d['pooled_gen_over_nongen']) for d in lv], 'pooled gen/nongen')
    reg_pts = [(d['speed_tok_s'], d['reg_median_turn_share_generation'] / max(1e-12, 1 - d['reg_median_turn_share_generation'])) for d in lv]
    reg_ng_pts = [(d['speed_tok_s'], (1 - d['reg_median_turn_share_nongen']) / max(1e-12, d['reg_median_turn_share_nongen'])) for d in lv]
    meas_reg, meas_reg_status = interp_cross(reg_ng_pts, 'registered: (1 - median per-turn nongen share)/median per-turn nongen share')
    # generation stops being the largest bucket
    lg_pool = [(d['speed_tok_s'], d['mean_gen_s'] / max(d['mean_' + b + '_s'] for b in NONGEN)) for d in lv]
    lg_reg = [(d['speed_tok_s'], d['reg_median_turn_share_generation'] / max(d['reg_median_turn_share_' + b] for b in NONGEN)) for d in lv]
    ml_pool, ml_pool_st = interp_cross(lg_pool, 'pooled gen / largest non-gen bucket')
    ml_reg, ml_reg_st = interp_cross(lg_reg, 'registered gen / largest non-gen median per-turn share')
    pred_eq1 = a1 / b1 if b1 > 0 else None
    pred_eq2 = a2 / b2 if (a2 > 0 and b2 > 0) else None
    maxb = max(NONGEN, key=lambda b: cb[b])
    pred_lg = a1 / cb[maxb] if cb[maxb] > 0 else None

    def disc(p, m):
        return 100 * (p - m) / m if (p and m) else None
    return {'subset': subset_name, 'balanced': 'only recordings (task, rep) included at all 5 levels', 'recordings_dropped_for_balance': dropped,
            'n_runs_per_level': {d['level']: d['n_runs'] for d in lv}, 'levels': lv,
            'turn_level_model_registered_statistic': turn_model(rs, turns, arm),
            'model': 'T(s) = a/s + b; a = generation work (tokens), b = non-generation time (TTFT+round trip, tool, overhead), constant in s',
            'M1_bucket_fit': {'a_tok': a1, 'b_nongen_s': b1, 'b_components_s': cb,
                              'gen_fit_rmse_pct': math.sqrt(statistics.mean([d['M1_gen_resid_pct'] ** 2 for d in lv if d['M1_gen_resid_pct'] is not None])),
                              'total_fit_rmse_pct': math.sqrt(statistics.mean([d['M1_resid_pct'] ** 2 for d in lv])),
                              'total_fit_max_abs_resid_pct': max(abs(d['M1_resid_pct']) for d in lv),
                              'nongen_cv_across_levels': statistics.pstdev([d['mean_nongen_s'] for d in lv]) / b1 if b1 else None},
            'M2_ols_total_fit': {'a_tok': a2, 'b_s': b2, 'r2': 1 - sum(e * e for e in res2) / ss_tot if ss_tot else None,
                                 'total_fit_rmse_pct': math.sqrt(statistics.mean([d['M2_resid_pct'] ** 2 for d in lv])),
                                 'total_fit_max_abs_resid_pct': max(abs(d['M2_resid_pct']) for d in lv)},
            'out_of_sample_native': oos,
            'crossover_gen_equals_nongen': {'predicted_M1_tok_s': pred_eq1, 'predicted_M2_tok_s': pred_eq2,
                                            'measured_pooled_tok_s': meas_eq, 'measured_pooled_status': meas_eq_status,
                                            'discrepancy_M1_vs_measured_pooled_pct': disc(pred_eq1, meas_eq),
                                            'measured_registered_tok_s': meas_reg, 'measured_registered_status': meas_reg_status,
                                            'discrepancy_M1_vs_measured_registered_pct': disc(pred_eq1, meas_reg)},
            'crossover_gen_stops_largest': {'predicted_M1_tok_s': pred_lg, 'predicted_vs_bucket': maxb,
                                            'measured_pooled_tok_s': ml_pool, 'measured_pooled_status': ml_pool_st,
                                            'discrepancy_pooled_pct': disc(pred_lg, ml_pool),
                                            'measured_registered_tok_s': ml_reg, 'measured_registered_status': ml_reg_st}}


def wcsv(rows, p):
    rows = list(rows)
    keys = []
    for r in rows:
        for k in r:
            if k not in keys and not isinstance(r[k], (list, dict)):
                keys.append(k)
    with open(p, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys, extrasaction='ignore'); w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in keys})


def main():
    os.makedirs(OUT + '/checkpoint', exist_ok=True)
    ck = OUT + '/checkpoint/run_rows.jsonl'
    items = enumerate_runs()
    rows, turns = [], []
    open(ck, 'w').close()
    for it in items:
        r, pt = load_run(*it)
        rows.append(r); turns.extend(pt)
        with open(ck, 'a') as f:
            f.write(json.dumps(r, default=str) + '\n')
    wcsv(rows, OUT + '/run_records.csv')
    wcsv(turns, OUT + '/per_turn.csv')
    inc = [r for r in rows if not r['excluded']]

    # ---- per arm x level
    lvl = {}
    for arm in ARMS:
        lvl[arm] = {}
        for L in LEVELS:
            rr = [r for r in rows if r['arm'] == arm and r['level'] == L]
            tt = [t for t in turns if t['arm'] == arm and t['level'] == L]
            s = level_stats(rr, tt)
            s['excluded_runs'] = [{'run': f"{r['task_id']}/{L}/{r['rep']}", 'reason': r['exclusion_reason'], 'run_dir': r['run_dir']} for r in rr if r['excluded']]
            s['n_runs_attempted'] = len(rr)
            s['sensitivity_without_timed_out_runs'] = {k: v for k, v in level_stats([r for r in rr if not r['agent_timed_out']], tt).items()
                                                       if k in ('n_runs', 'n_turns', 'registered_median_per_turn_share', 'pooled_time_share', 'largest_bucket', 'largest_nongen_bucket')}
            reg_ng = s['registered_median_per_turn_share']['nongen']['median']
            ptask = {}
            for t in tt:
                if (t['task_id'], t['rep']) in {(r['task_id'], r['rep']) for r in rr if not r['excluded']}:
                    ptask.setdefault(t['task_id'], []).append(t['share_nongen'])
            ptask = {k: statistics.median(v) for k, v in sorted(ptask.items())}
            s['sc001b'] = {'median_per_turn_nongen_share': reg_ng, 'exceeds_50pct_registered': reg_ng > 0.5,
                           'per_task_median_per_turn_nongen_share': ptask, 'tasks_above_50pct': sum(1 for v in ptask.values() if v > 0.5),
                           'per_repeat_median_per_turn_nongen_share': {rp: statistics.median([t['share_nongen'] for t in tt if t['rep'] == rp and (t['task_id'], rp) in {(r['task_id'], r['rep']) for r in rr if not r['excluded']}]) for rp in ('rep1', 'rep2', 'rep3')},
                           'pooled_nongen_share': s['pooled_time_share']['nongen'],
                           'nongen_share_of_median_turn_wall': (1 - s['median_turn_gen_ms'] / s['turn_net_ms']['median']) if s['turn_net_ms'].get('median') else None}
            lvl[arm][L] = s
    # ---- per task x arm x level cells (RR-004a, RR-008, RR-010)
    cells = []
    for arm in ARMS:
        for L in LEVELS:
            for task in sorted({r['task_id'] for r in rows}):
                x = [r for r in inc if r['arm'] == arm and r['level'] == L and r['task_id'] == task]
                if not x:
                    continue
                c = {'arm': arm, 'level': L, 'task_id': task, 'achieved_repeats': len(x), 'planned_repeats': 3,
                     'n_pass': sum(1 for r in x if r['task_pass'] is True), 'n_timed_out': sum(1 for r in x if r['agent_timed_out'])}
                for m in ('wall_s', 'active_s', 'turns', 'llm_requests', 'input_tokens', 'output_tokens', 'spend_usd', 'codemode_calls',
                          'rate_limit_wait_s', 'ttft_roundtrip_s') + tuple('pooled_share_' + b for b in B):
                    v = [r[m] for r in x]
                    c[m + '_median'] = statistics.median(v); c[m + '_min'] = min(v); c[m + '_max'] = max(v)
                c['spend_usd_sum'] = sum(r['spend_usd'] for r in x)
                c['source_run_dirs'] = ';'.join(r['run_dir'] for r in x)
                cells.append(c)
    for c in cells:
        if c['arm'] == 'fix':
            b = next((d for d in cells if d['arm'] == 'baseline' and d['level'] == c['level'] and d['task_id'] == c['task_id']), None)
            if b:
                c['speedup_wall_median_ratio_baseline_over_fix'] = b['wall_s_median'] / c['wall_s_median']
                c['speedup_active_median_ratio_baseline_over_fix'] = b['active_s_median'] / c['active_s_median']
    wcsv(cells, OUT + '/cells_task_level.csv')

    # ---- paired comparison
    paired = {}; pair_rows = []
    for L in LEVELS:
        pr = pairs_for(inc, L)
        for (task, rep), b, f in pr:
            pair_rows.append({'level': L, 'task_id': task, 'rep': rep, **{f'baseline_{m}': b[m] for m, _ in PAIR_METRICS},
                              **{f'fix_{m}': f[m] for m, _ in PAIR_METRICS}, **{f'diff_{m}': f[m] - b[m] for m, _ in PAIR_METRICS},
                              'baseline_pass': b['task_pass'], 'fix_pass': f['task_pass'], 'baseline_timed_out': b['agent_timed_out'],
                              'fix_timed_out': f['agent_timed_out'], 'fix_codemode_calls': f['codemode_calls'], 'fix_nested_tool_calls': f['nested_tool_calls'],
                              'baseline_run_dir': b['run_dir'], 'fix_run_dir': f['run_dir']})
        excl_pairs = [f"{r['task_id']}/{r['rep']}" for r in rows if r['level'] == L and r['excluded']]
        paired[L] = {'pairing': 'task x repeat index; baseline rep k and fix rep k are independent live recordings (and their replays), not the same conversation',
                     'unpaired_because_excluded': excl_pairs,
                     'all_pairs': compare(pr),
                     'without_timed_out_pairs': compare([p for p in pr if not p[1]['agent_timed_out'] and not p[2]['agent_timed_out']]),
                     'as_treated_codemode_used': compare([p for p in pr if p[2]['codemode_calls'] > 0]),
                     'as_treated_codemode_not_used': compare([p for p in pr if p[2]['codemode_calls'] == 0])}
    wcsv(pair_rows, OUT + '/paired_pairs.csv')
    fixr = [r for r in rows if r['arm'] == 'fix']
    uptake = {}
    for L in LEVELS:
        x = [r for r in fixr if r['level'] == L]
        uptake[L] = {'n_fix_runs': len(x), 'runs_with_codemode': sum(1 for r in x if r['codemode_calls'] > 0),
                     'codemode_calls': sum(r['codemode_calls'] for r in x), 'nested_tool_calls': sum(r['nested_tool_calls'] for r in x),
                     'top_level_tool_calls': sum(r['tool_calls_top_level'] for r in x),
                     'codemode_share_of_top_level_tool_calls': (sum(r['codemode_calls'] for r in x) / sum(r['tool_calls_top_level'] for r in x)) if x else None,
                     'runs': sorted(f"{r['task_id']}/{r['rep']}:{r['codemode_calls']}cm/{r['nested_tool_calls']}nested" for r in x if r['codemode_calls'] > 0)}
    base_cm = sum(r['codemode_calls'] for r in rows if r['arm'] == 'baseline')

    # ---- Amdahl
    am = {}
    for arm in ARMS:
        am[arm] = {'all_runs': amdahl(rows, turns, arm, 'all included runs', lambda r: True)}
        cens = {(r['task_id'], r['rep']) for r in rows if r['arm'] == arm and r['agent_timed_out']}
        am[arm]['without_censored_recordings'] = amdahl(rows, turns, arm, 'recordings (task, rep) with no timed-out run at any level removed', lambda r, c=cens: (r['task_id'], r['rep']) not in c)
        ct = {r['task_id'] for r in rows if r['arm'] == arm and r['agent_timed_out']}
        am[arm]['without_tasks_with_timeouts'] = amdahl(rows, turns, arm, 'tasks with any timed-out run removed: ' + ','.join(sorted(ct)), lambda r, c=ct: r['task_id'] not in c)
    lc = []
    for arm in ARMS:
        for sub, v in am[arm].items():
            for d in v['levels']:
                lc.append({'arm': arm, 'subset': sub, **d})
    wcsv(lc, OUT + '/levels_curve.csv')
    # per-task fits with analyze.py's own fit_time_model (reuse)
    anrows = []
    for r in inc:
        spd = float(r['level']) if r['level'] != 'native' else r['measured_gen_tok_s']
        anrows.append({'task_id': r['task_id'], 'arm': r['arm'], 'level': r['level'], 'speed_tok_s': spd,
                       'bucket_generation_s': r['generation_s'], 'nongen_s': r['nongen_s'], 'bucket_sum_s': r['bucket_sum_s'],
                       'synthetic': False, 'source_run_dir': r['run_dir']})
    tfits = AN.fit_time_model(anrows)
    wcsv(tfits, OUT + '/amdahl_task_fits.csv')

    # ---- validity
    val = []
    for arm in ARMS:
        for L in PACED:
            for task in sorted({r['task_id'] for r in rows}):
                x = [r for r in rows if r['arm'] == arm and r['level'] == L and r['task_id'] == task]
                if not x:
                    continue
                req = sum(r['replay_requests'] or 0 for r in x); dv = sum(r['n_body_diverged'] or 0 for r in x)
                val.append({'arm': arm, 'level': L, 'task_id': task, 'n_runs': len(x), 'n_valid': sum(1 for r in x if r['valid']),
                            'runs_with_body_divergence': sum(1 for r in x if (r['n_body_diverged'] or 0) > 0),
                            'requests': req, 'requests_body_diverged': dv, 'body_divergence_rate': dv / req if req else None,
                            'diverged_trajectory': sum(1 for r in x if r['diverged_trajectory']),
                            'request_count_match': sum(1 for r in x if r['request_count_match']),
                            'agent_timeouts': sum(1 for r in x if r['agent_timed_out']),
                            'host_sleep_events': sum(r['n_host_sleep_events'] or 0 for r in x),
                            'host_sleep_checked': sum(1 for r in x if r['host_sleep_checked']),
                            'pacing_err_pct_max': max(r['pacing_err_pct'] or 0 for r in x),
                            'proxy_all_replay_mode': all(r['proxy_all_replay_mode'] for r in x)})
    wcsv(val, OUT + '/validity_task_level.csv')
    rep_rows = [r for r in rows if r['mode'] == 'replay']
    live_rows = [r for r in rows if r['mode'] == 'live']
    validity = {}
    for arm in ARMS:
        rr = [r for r in rep_rows if r['arm'] == arm]; lr = [r for r in live_rows if r['arm'] == arm]
        req = sum(r['replay_requests'] or 0 for r in rr); dv = sum(r['n_body_diverged'] or 0 for r in rr)
        st = rj(f'{ROOT}/results/{arm}_replay/status.json'); ls = rj(f'{ROOT}/results/{arm}_live/status.json')
        waits = jl(f'{ROOT}/results/{arm}_replay/driver_waits.jsonl')
        validity[arm] = {
            'replay': {'n_runs': len(rr), 'n_valid': sum(1 for r in rr if r['valid']),
                       'runs_with_body_divergence': sum(1 for r in rr if (r['n_body_diverged'] or 0) > 0),
                       'requests': req, 'requests_body_diverged': dv, 'body_divergence_rate': dv / req if req else None,
                       'by_level': {L: {'runs_with_body_divergence': sum(1 for r in rr if r['level'] == L and (r['n_body_diverged'] or 0) > 0),
                                        'body_divergence_rate': (sum(r['n_body_diverged'] or 0 for r in rr if r['level'] == L) /
                                                                 max(1, sum(r['replay_requests'] or 0 for r in rr if r['level'] == L)))} for L in PACED},
                       'diverged_trajectory': sum(1 for r in rr if r['diverged_trajectory']),
                       'status_runs_diverged_trajectory': st.get('runs_diverged_trajectory'),
                       'request_count_match_runs': sum(1 for r in rr if r['request_count_match']),
                       'n_exhausted_total': sum(r['n_exhausted'] or 0 for r in rr),
                       'agent_timeouts': sum(1 for r in rr if r['agent_timed_out']),
                       'harness_invalid': [f"{r['task_id']}/{r['level']}/{r['rep']}: {r['flags']}" for r in rr if not r['valid']],
                       'host_sleep_events_in_kept_runs': sum(r['n_host_sleep_events'] or 0 for r in rr),
                       'host_sleep_checked_runs': sum(1 for r in rr if r['host_sleep_checked']),
                       'host_sleep_reruns_invalid_dirs': len(glob.glob(f'{ROOT}/experiments/runs/{arm}_replay/_invalid/*')),
                       'interrupted_attempts': len(st.get('interrupted_attempts') or []),
                       'driver_guard_waits': len(waits),
                       'pacing_err_pct_max': max(r['pacing_err_pct'] or 0 for r in rr),
                       'pacing_err_pct_median': statistics.median([r['pacing_err_pct'] or 0 for r in rr]),
                       'ttft_served_minus_target_ms_median_of_runs': statistics.median([r['ttft_served_minus_target_ms_median'] for r in rr if r['ttft_served_minus_target_ms_median'] is not None]),
                       'proxy_replay_mode_only_runs': sum(1 for r in rr if r['proxy_all_replay_mode'])},
            'live': {'n_runs': len(lr), 'n_valid_state': sum(1 for r in lr if r['valid']),
                     'served_by_cerebras_only_runs': sum(1 for r in lr if r['served_by_cerebras_only']),
                     'proxy_responses': sum(r['proxy_responses'] for r in lr), 'proxy_200': sum(r['proxy_200'] for r in lr),
                     'proxy_429': sum(r['proxy_429'] for r in lr), 'proxy_200_not_cerebras': sum(r['proxy_200_not_cerebras'] for r in lr),
                     'sse_chunks_provider_cerebras': sum(r['sse_chunks_provider_cerebras'] for r in lr),
                     'sse_chunks_provider_other': sum(r['sse_chunks_provider_other'] for r in lr),
                     'invalid_attempts': sum(r['invalid_attempts'] for r in lr), 'sleep_attempts': sum(r['sleep_attempts'] for r in lr),
                     'host_sleep_reruns_invalid_dirs': len(glob.glob(f'{ROOT}/experiments/runs/{arm}_live/_invalid/*')),
                     'agent_timeouts': sum(1 for r in lr if r['agent_timed_out']),
                     'spend_usd_proxy_sum': sum(r['spend_usd'] for r in lr), 'status_cost_usd_usage_sum': ls.get('cost_usd_usage_sum'),
                     'proxy_upstream_ttft_ms_median_of_runs': statistics.median([r['proxy_ttft_ms_median'] for r in lr if r['proxy_ttft_ms_median']]),
                     'proxy_added_ttft_path_ms_median_of_runs': statistics.median([r['proxy_added_ttft_path_ms_median'] for r in lr if r['proxy_added_ttft_path_ms_median'] is not None])},
        }
    inst = []
    for arm in ARMS:
        for task in sorted({r['task_id'] for r in rows}):
            for rep in ('rep1', 'rep2', 'rep3'):
                x = [r for r in rows if r['arm'] == arm and r['task_id'] == task and r['rep'] == rep and not r['excluded'] and not r['agent_timed_out']]
                tt = [r['tool_execution_s'] for r in x]
                if len(tt) >= 2 and min(tt) > 1 and max(tt) / min(tt) > 1.5:
                    inst.append({'run': f'{arm}/{task}/{rep}', 'tool_execution_s_by_level': {r['level']: round(r['tool_execution_s'], 1) for r in x}})
    validity['tool_time_not_speed_invariant'] = {'rule': 'same recording, non-timed-out runs, max/min tool_execution across levels > 1.5 (tools are re-executed live at each level)', 'runs': inst}
    validity['rosetta'] = {'image_arch': sorted({str(r['image_arch']) for r in rows}), 'host_arch': sorted({str(r['host_arch']) for r in rows}),
                           'note': 'all TB2 images are linux/amd64 only; every run executed tools under Rosetta emulation on an arm64 Colima VM, inflating tool_execution (spec Risks)'}
    validity['openrouter_hop'] = 'route client->local proxy->OpenRouter->Cerebras; the relay hop is inside ttft_roundtrip and not separated (Amendment 4 item 6); replays reuse the recorded per-request TTFT, so the hop is carried into every paced level'
    # ---- spec checks
    checks = {
        'RR001a_runs_with_required_events': sum(1 for r in rows if r['events_required_present']),
        'RR001a_runs_with_tool_events': sum(1 for r in rows if r['tool_events_present']),
        'RR001b_runs_bucket_check_file_pass': sum(1 for r in rows if r['bucket_check_pass_file'] is True),
        'RR001b_negative_buckets_total': sum(r['bucket_neg_count'] for r in rows),
        'RR001b_max_abs_sum_err_ms': max(r['bucket_max_sum_err_ms'] for r in rows),
        'RR002a_models': sorted({str(r['model']) for r in rows}), 'RR002a_pins': sorted({r['provider_pin'] for r in rows}),
        'RR002c_baseline_codemode_cfg': sorted({r['codemode_cfg'] for r in rows if r['arm'] == 'baseline'}),
        'RR002c_baseline_codemode_calls': base_cm,
        'fix_codemode_cfg': sorted({r['codemode_cfg'] for r in rows if r['arm'] == 'fix'}),
        'skills': sorted({r['skills'] for r in rows}), 'pi_versions': sorted({str(r['pi_version']) for r in rows}),
        'timeout_policies': sorted({str(r['timeout_policy']) for r in rows}),
        'RR009_runs_with_fields': sum(1 for r in rows if r['rr009_fields_ok']), 'n_runs_total': len(rows),
        'RR008_achieved_repeats': {f'{arm}/{L}': sorted({c['achieved_repeats'] for c in cells if c['arm'] == arm and c['level'] == L}) for arm in ARMS for L in LEVELS},
    }
    pilot = rj(ROOT + '/results/pilot/pilot_summary.json') or {}
    checks['SC002_pilot'] = {k: pilot.get(k) for k in ('bucket_check_pass', 'turns', 'llm_requests', 'input_tokens_uncached', 'output_tokens', 'task_pass') if k in pilot}
    res = {'schema': 'fh-final-results/1', 'generated_by': 'experiments/analysis/full_analysis.py',
           'definitions': {'registered_statistic': 'median over all non-rate-limited turns (pooled across runs of the arm x level) of bucket/turn_net (run_protocol.md s8); IQR = p25-p75',
                           'pooled_time_share': 'sum of bucket time / sum of four buckets over the same turns (sensitivity)',
                           'wall_s': 'agent span agent_start->agent_end incl. rate-limit wait', 'active_s': 'wall_s minus logged rate-limit wait',
                           'nongen': 'ttft_roundtrip + tool_execution + harness_overhead',
                           'native_speed': 'measured pooled output tokens / generation seconds (live)',
                           'timed_out_runs': 'kept in main results; tool_execution and wall are right-censored at the agent timeout; sensitivity without them given',
                           'excluded': 'driver valid=false or live state!=valid or provider not Cerebras; superseded_direct_cerebras/ and _invalid/ never read',
                           'spend': 'live: sum of proxy cost_usd (OpenRouter usage); replay: 0 actual API spend (no upstream calls)'},
           'n_runs': {f'{arm}/{L}': lvl[arm][L]['n_runs'] for arm in ARMS for L in LEVELS},
           'levels': lvl, 'paired_fix_vs_baseline': paired, 'codemode_uptake': uptake, 'amdahl': am,
           'amdahl_task_fits_csv': 'results/final/amdahl_task_fits.csv', 'validity': validity, 'spec_checks': checks}
    json.dump(res, open(OUT + '/results.json', 'w'), indent=1, default=str)
    print(json.dumps({'n_rows': len(rows), 'n_turns': len(turns), 'excluded': [r['run_dir'] for r in rows if r['excluded']]}))


if __name__ == '__main__':
    main()
