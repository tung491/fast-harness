#!/usr/bin/env python3
"""Candidate removable-share estimates for the fix-selection rule (RR-006a), OpenRouter baseline (30 runs).
Reads results/baseline_native/{per_turn,tool_calls,per_run}.csv and run-dir timing/proxy logs (read-only).
Writes results/fix_selection/candidates.json. Stdlib only. Usage: python3 -I candidates.py"""
import csv, json, re, statistics
ROOT='/Users/tung491/orca/projects/fast_harness'
NAT=ROOT+'/results/baseline_native'; OUT=ROOT+'/results/fix_selection'
runs=list(csv.DictReader(open(NAT+'/per_run.csv')))
turns=list(csv.DictReader(open(NAT+'/per_turn.csv')))
calls=list(csv.DictReader(open(NAT+'/tool_calls.csv')))
for t in turns:
    for k in t:
        if k.endswith('_ms') or k.startswith('share_'): t[k]=float(t[k]) if t[k] not in ('','None') else None
    for k in ('turn','n_tools','input_tokens','n_requests'): t[k]=int(t[k])
calls=[c for c in calls if c['unfinished']!='True']   # unfinished (cut by timeout) calls have no duration
for c in calls: c['dur_ms']=float(c['dur_ms']); c['turn']=int(c['turn'])
RO=set('ls cat head tail grep egrep rg find wc file stat pwd which echo tree less more readelf objdump strings xxd hexdump od nm ldd du df env printenv id whoami uname date type diff cmp md5sum sha256sum'.split())
def ro_cmd(cmd):
    if cmd is None: return False
    if re.search(r'(^|[^0-9&2])>{1,2}(?!&)', cmd) or ' -i' in cmd or 'tee ' in cmd: return False
    for s in re.split(r'&&|\|\||;|\|', cmd):
        w=s.strip().split()
        if not w: continue
        h=w[0]
        if h=='cd': continue
        if h=='git' and len(w)>1 and w[1] in ('status','log','diff','show','branch','ls-files','rev-parse','grep'): continue
        if h=='sed' and '-n' in w: continue
        if h in ('awk','sort','uniq','cut','tr','column','nl','xargs'): continue
        if h not in RO: return False
    return True
by_turn={}
for c in calls:
    c['ro']=(c['tool'] in ('read','ls','grep','find')) or (c['tool']=='bash' and ro_cmd(c['cmd']))
    by_turn.setdefault((c['run'],c['turn']),[]).append(c)
def est(sel):
    T=[t for t in turns if t['run'] in sel]
    ttft=sum(t['ttft_roundtrip_ms'] for t in T); tool=sum(t['tool_execution_ms'] for t in T); ov=sum(t['harness_overhead_ms'] for t in T)
    res={'n_runs':len(sel),'n_turns':len(T),'ttft_roundtrip_total_s':ttft/1000,'tool_execution_total_s':tool/1000,'harness_overhead_total_s':ov/1000}
    lo=hi=0.0; nlo=nhi=0
    for r in sel:
        tt=sorted([t for t in T if t['run']==r],key=lambda x:x['turn'])
        def chains(pred):
            out=[];cur=[]
            for t in tt:
                if pred(t): cur.append(t)
                else:
                    if cur: out.append(cur); cur=[]
            if cur: out.append(cur)
            return out
        def is_ro(t):
            cs=by_turn.get((r,t['turn']),[]); return len(cs)>0 and all(c['ro'] for c in cs)
        for ch in chains(is_ro):
            for t in ch[1:]: lo+=t['ttft_roundtrip_ms']; nlo+=1
        for ch in chains(lambda t:t['n_tools']>0):
            for t in ch[1:]: hi+=t['ttft_roundtrip_ms']; nhi+=1
    res['A_fewer_round_trips']={'removed_s_lo':lo/1000,'removed_turns_lo':nlo,'pct_of_bucket_lo':100*lo/ttft,
        'removed_s_hi':hi/1000,'removed_turns_hi':nhi,'pct_of_bucket_hi':100*hi/ttft,
        'parallel_tool_saving_s':sum(sum(c['dur_ms'] for c in cs)-max(c['dur_ms'] for c in cs) for (k,cs) in by_turn.items() if k[0] in sel and len(cs)>1)/1000}
    xs=[t['input_tokens'] for t in T]; ys=[t['ttft_roundtrip_ms'] for t in T]
    mx,my=statistics.mean(xs),statistics.mean(ys); sxx=sum((x-mx)**2 for x in xs)
    slope=sum((x-mx)*(y-my) for x,y in zip(xs,ys))/sxx if sxx else 0
    rem=max(0,slope)*0.5*sum(xs)
    res['F_compact_tool_results']={'ols_ttft_ms_per_uncached_input_token':slope,'intercept_ms':my-slope*mx,'uncached_input_tokens_total':sum(xs),
        'removed_s_if_50pct_uncached_removed':rem/1000,'pct_of_bucket':100*rem/ttft}
    res['median_turn_ttft_ms']=statistics.median(ys)
    C=[c for c in calls if c['run'] in sel]; d=[c['dur_ms'] for c in C]
    long=[c for c in C if c['dur_ms']>=10000]
    floor=statistics.median([x for x in d if x<1000])
    res['tool_side']={'n_calls':len(C),'median_call_ms':statistics.median(d),'frac_calls_under_1s':sum(1 for x in d if x<1000)/len(d),
        'n_calls_ge_10s':len(long),'time_in_calls_ge_10s_s':sum(c['dur_ms'] for c in long)/1000,'pct_tool_time_in_calls_ge_10s':100*sum(c['dur_ms'] for c in long)/sum(d),
        'floor_ms(median call <1s)':floor,
        'C_warm_removed_s(floor->20ms)':sum(max(0,min(x,floor)-20) for x in d)/1000,
        'D_readonly_tool_time_s':sum(c['dur_ms'] for c in C if c['ro'])/1000,
        'top_calls':[{k:c[k] for k in ('run','turn','tool','dur_ms','cmd')} for c in sorted(C,key=lambda c:-c['dur_ms'])[:10]]}
    return res
loc=[]
for r in runs:
    rd=r['run_dir']
    px=[json.loads(l) for l in open(rd+'/proxy.jsonl') if l.strip()]; px=[p for p in px if p.get('status')==200]
    ev=[json.loads(l) for l in open(rd+'/timing.jsonl') if l.strip()]
    seq=[];req=None
    for e in ev:
        if e['type']=='before_provider_request': req=e['t']
        if e['type']=='after_provider_response' and e.get('status') not in (200,None): req=None
        if e['type']=='first_token' and req is not None: seq.append(e['t']-req); req=None
    for a,p in zip(seq,px):
        if p.get('ttft_ms') is None: continue
        loc.append({'run':r['run'],'pi_ttft_ms':a,'upstream_ttft_ms':p['ttft_ms'],'proxy_added_ms':(p.get('added_latency_ms') or {}).get('ttft_path')})
local=[x['pi_ttft_ms']-x['upstream_ttft_ms'] for x in loc]
allr=[r['run'] for r in runs]; unc=[r['run'] for r in runs if r['timed_out']!='True']
out={'all_runs':est(set(allr)),'without_timed_out_runs':est(set(unc)),
     'per_rep':{k:est(set(x for x in allr if x.endswith('/'+k))) for k in ('rep1','rep2','rep3')},
     'ttft_decomposition':{'n_matched_requests':len(loc),'median_pi_ttft_ms':statistics.median(x['pi_ttft_ms'] for x in loc),
        'median_upstream_ttft_ms':statistics.median(x['upstream_ttft_ms'] for x in loc),'median_local_ms':statistics.median(local),
        'sum_local_s':sum(local)/1000,'sum_pi_ttft_s':sum(x['pi_ttft_ms'] for x in loc)/1000,
        'pct_local_of_pi_ttft':100*sum(local)/sum(x['pi_ttft_ms'] for x in loc),
        'median_proxy_added_ms':statistics.median(x['proxy_added_ms'] for x in loc if x['proxy_added_ms'] is not None)}}
for k in ('all_runs','without_timed_out_runs'):
    out[k]['E_trim_protocol_overhead_pct_upper']=out['ttft_decomposition']['pct_local_of_pi_ttft']
json.dump(out,open(OUT+'/candidates.json','w'),indent=2)
def strip(o):
    if isinstance(o,dict): return {k:strip(v) for k,v in o.items() if k!='top_calls'}
    return o
print(json.dumps(strip(out),indent=1))
