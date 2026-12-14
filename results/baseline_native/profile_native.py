#!/usr/bin/env python3
"""Native-speed (live OpenRouter->Cerebras record mode) four-bucket profile of the 30 baseline recordings
(10 tasks x 3 reps). Read-only over experiments/runs/baseline_live/ (skips _invalid, _driver_backup);
writes only to results/baseline_native/. Stdlib only, no network. Usage: python3 -I profile_native.py"""
import csv, json, os, statistics, glob, re
ROOT='/Users/tung491/orca/projects/fast_harness'
RUNS=ROOT+'/experiments/runs/baseline_live'
OUT=ROOT+'/results/baseline_native'
B=('generation','ttft_roundtrip','tool_execution','harness_overhead')
status=json.load(open(ROOT+'/results/baseline_live/status.json'))
keys=sorted(status['runs'])
per_run=[]; per_turn=[]; calls=[]; prov=[]
for key in keys:
    st=status['runs'][key]; task,rep=key.split('/')
    rd=RUNS+'/'+task+'/'+rep
    assert os.path.realpath(rd)==os.path.realpath(st['run_dir']), key
    rows=list(csv.DictReader(open(rd+'/buckets.csv')))
    sb=json.load(open(rd+'/summary_buckets.json'))
    tp=json.load(open(rd+'/timeout_policy.json'))
    summ=json.load(open(rd+'/summary.json'))
    # provider verification: proxy.jsonl per response + every SSE chunk in recording/
    px=[json.loads(l) for l in open(rd+'/proxy.jsonl') if l.strip()]
    ok200=[p for p in px if p.get('status')==200]
    bad=[p['n'] for p in ok200 if set(p.get('providers') or [])!={'Cerebras'} or p.get('provider_ok') is not True]
    non200=[(p['n'],p['status']) for p in px if p.get('status')!=200]
    sse_prov={}
    for f in glob.glob(rd+'/recording/*.sse'):
        for m in re.findall(r'"provider":"([^"]*)"', open(f,errors='replace').read()):
            sse_prov[m]=sse_prov.get(m,0)+1
    pc=json.load(open(rd+'/provider_check.json'))
    prov.append({'run':key,'proxy_responses':len(px),'status200':len(ok200),'non200':json.dumps(non200),
        'status200_not_cerebras':len(bad),'sse_provider_counts':json.dumps(sse_prov),
        'provider_check_seen':'/'.join(pc.get('providers_seen',[])),'status_providers_seen':'/'.join(st['providers_seen']),
        'served_by_cerebras_only': len(bad)==0 and set(sse_prov)=={'Cerebras'} and st['provider_pin_ok'] is True})
    # tool calls (durations from timing.jsonl, args from session)
    args={}
    for sf in glob.glob(rd+'/session/*.jsonl'):
        for l in open(sf):
            try: e=json.loads(l)
            except Exception: continue
            m=e.get('message') or {}
            if m.get('role')=='assistant':
                for c in m.get('content') or []:
                    if isinstance(c,dict) and c.get('type')=='toolCall': args[c['id']]=c.get('arguments')
    ev=[json.loads(l) for l in open(rd+'/timing.jsonl') if l.strip()]
    turn=-1; starts={}
    for e in ev:
        if e['type']=='turn_start': turn=e.get('turnIndex',turn+1)
        if e['type']=='tool_execution_start': starts[e['toolCallId']]=(e['t'],turn)
        if e['type']=='tool_execution_end':
            s,tn=starts.pop(e['toolCallId'],(None,turn))
            a=args.get(e['toolCallId']) or {}
            cmd=a.get('command') if isinstance(a,dict) else None
            calls.append({'run':key,'task':task,'rep':rep,'turn':tn,'tool':e.get('toolName'),'dur_ms':(e['t']-s) if s else e.get('durationMs'),
              'isError':e.get('isError'),'unfinished':False,'cmd':(cmd or json.dumps(a))[:160].replace('\n',' ')})
    for cid,(s,tn) in starts.items():   # cut by the timeout: no end event
        a=args.get(cid) or {}; cmd=a.get('command') if isinstance(a,dict) else None
        calls.append({'run':key,'task':task,'rep':rep,'turn':tn,'tool':None,'dur_ms':None,'isError':None,'unfinished':True,
                      'cmd':(cmd or json.dumps(a))[:160].replace('\n',' ')})
    ok=[r for r in rows if r['rate_limited']!='True']
    tot={b:sum(float(r[b+'_ms']) for r in ok) for b in B}; net=sum(tot.values())
    for r in ok:
        n=float(r['turn_net_ms'])
        per_turn.append({'run':key,'task':task,'rep':rep,'turn':int(r['turn']),'turn_net_ms':n,'n_requests':int(r['n_requests']),
           'n_tools':int(r['n_tools']),'tool_names':r['tool_names'],'output_tokens':int(r['output_tokens']),
           'input_tokens':int(r['input_tokens']),'cache_read_tokens':int(r['cache_read_tokens'] or 0),
           'timed_out_run':bool(st['agent_timed_out']),
           **{b+'_ms':float(r[b+'_ms']) for b in B},**{'share_'+b:(float(r[b+'_ms'])/n if n>0 else None) for b in B}})
    gen_tok=sum(int(r['output_tokens']) for r in ok)
    per_run.append({'run':key,'task':task,'rep':rep,'run_dir':rd,'timed_out':bool(st['agent_timed_out']),
        'timeout_limit_s':tp['limit_s'],'active_s':tp['active_s'],'wall_s':tp['wall_s'],'exit_code':tp['exit_code'],
        'task_pass':st['task_pass'],'summary_task_pass':summ.get('task_pass'),
        'turns':len(rows),'ok_turns':len(ok),'rl_turns':len(rows)-len(ok),'llm_requests':st['llm_requests'],
        'net_bucket_sum_s':net/1000,**{b+'_s':tot[b]/1000 for b in B},**{'share_'+b:(tot[b]/net if net>0 else None) for b in B},
        'rate_limit_wait_s':sb['rate_limit_wait_ms']/1000,'rate_limit_wait_s_timeout_policy':tp['rate_limit_wait_s'],
        'agent_span_s':sb['agent_span_ms']/1000,'between_turn_gap_s':sb['between_turn_gap_ms']/1000,
        'measured_gen_tok_s':gen_tok/(tot['generation']/1000) if tot['generation']>0 else None,
        'bucket_check_pass':st['bucket_check_pass'],'state':st['state'],'cost_usd':st['cost_usd_usage_sum']})
def med(xs):
    xs=[x for x in xs if x is not None]; return statistics.median(xs) if xs else None
def pooled(sel):
    rs=[x for x in per_run if x['run'] in sel]; tr=[x for x in per_turn if x['run'] in sel]
    tot={b:sum(x[b+'_s'] for x in rs) for b in B}; n=sum(tot.values())
    tasks=sorted(set(x['task'] for x in rs))
    # per-task: pool the task's runs
    pt={}
    for t in tasks:
        tt={b:sum(x[b+'_s'] for x in rs if x['task']==t) for b in B}; s=sum(tt.values())
        pt[t]={b:tt[b]/s for b in B}
    return {'n_runs':len(rs),'n_tasks':len(tasks),'n_turns_ok':len(tr),
      'pooled_time_s':tot,'pooled_share':{b:tot[b]/n for b in B},
      'median_turn_share':{b:med(x['share_'+b] for x in tr) for b in B},
      'median_run_share':{b:med(x['share_'+b] for x in rs) for b in B},
      'median_task_share(task-pooled)':{b:med(pt[t][b] for t in tasks) for b in B},
      'rate_limit_wait_s':sum(x['rate_limit_wait_s'] for x in rs),
      'rate_limit_wait_pct_of_span':100*sum(x['rate_limit_wait_s'] for x in rs)/sum(x['agent_span_s'] for x in rs),
      'pooled_measured_gen_tok_s':sum(y['output_tokens'] for y in tr)/tot['generation']}
allr=set(keys); unc=set(x['run'] for x in per_run if not x['timed_out'])
cens_tasks=set(x['task'] for x in per_run if x['timed_out'])
unc_tasks=set(x['run'] for x in per_run if x['task'] not in cens_tasks)
by_rep={r:pooled(set(k for k in keys if k.endswith('/'+r))) for r in ('rep1','rep2','rep3')}
def nongen_winner(stat): 
    s={b:v for b,v in stat.items() if b!='generation'}; return max(s,key=s.get)
prof={'schema':'fh-baseline-native-profile/2','level':'native (live OpenRouter->Cerebras record mode)','source':RUNS,
  'share_definition':'bucket / sum of four buckets over non-rate-limited turns; rate-limit wait excluded and shown separately',
  'rule_statistic':'median share across all turns of all 10 tasks (run_protocol.md s8), all 3 reps pooled',
  'all_runs':pooled(allr),'without_timed_out_runs':pooled(unc),'without_timed_out_tasks':pooled(unc_tasks),
  'per_rep':by_rep,'timed_out_runs':sorted(allr-unc),'tasks_with_timeouts':sorted(cens_tasks)}
prof['winners']={k:{'registered_median_turn':nongen_winner(prof[k]['median_turn_share']),'pooled_time':nongen_winner(prof[k]['pooled_share']),
   'median_run':nongen_winner(prof[k]['median_run_share'])} for k in ('all_runs','without_timed_out_runs','without_timed_out_tasks')}
prof['winners_per_rep']={r:{'registered_median_turn':nongen_winner(v['median_turn_share']),'pooled_time':nongen_winner(v['pooled_share'])} for r,v in by_rep.items()}
prof['provider_all_cerebras']=all(p['served_by_cerebras_only'] for p in prov)
prof['passes']=sum(1 for x in per_run if x['task_pass']); prof['timed_out_n']=len(allr-unc)
os.makedirs(OUT,exist_ok=True)
def wcsv(rows,p):
    with open(p,'w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
wcsv(per_run,OUT+'/per_run.csv'); wcsv(per_turn,OUT+'/per_turn.csv'); wcsv(calls,OUT+'/tool_calls.csv'); wcsv(prov,OUT+'/provider_check.csv')
json.dump(prof,open(OUT+'/profile.json','w'),indent=2)
print(json.dumps({k:prof[k] for k in ('winners','winners_per_rep','provider_all_cerebras','passes','timed_out_n','timed_out_runs')},indent=1))
