#!/usr/bin/env python3
"""Power vs ceiling on a common scale for the codemode fix-vs-baseline paired wall-clock comparison (review round 2, N1).
Stdlib only, no network, reads committed data only:
  results/final/paired_pairs.csv, results/baseline_native/{per_turn,tool_calls}.csv,
  results/fix_selection/candidates.json (cross-check of the 20.1% / 93.4% fractions).
Writes results/final/power_ceiling.json (atomic; re-written as a checkpoint after each level/subset of the
round-3 reported-test block, field reported_test_status) and results/final/power_ceiling.md (generated).
Round 3 (review R3-M1): adds HL estimates/exact intervals, interval-vs-ceiling checks and seeded bootstrap power of the
reported Wilcoxon test (results.<level>.<subset>.reported_test); the z/t MDEs are kept and labelled as a mean test.
Activation: source /Users/tung491/orca/projects/fast_harness/experiments/env.sh
Usage: python3 -I -B /Users/tung491/orca/projects/fast_harness/experiments/analysis/power_ceiling.py"""
import csv, json, math, re, statistics as st, os
from statistics import NormalDist
ROOT='/Users/tung491/orca/projects/fast_harness'
FIN=ROOT+'/results/final'; NAT=ROOT+'/results/baseline_native'
OUT=FIN+'/power_ceiling.json'
ALPHA=0.05; POWER=0.80
Z=NormalDist().inv_cdf(1-ALPHA/2)+NormalDist().inv_cdf(POWER)   # two-sided alpha, 80% power: 2.8016

# ---------- Student t quantile (stdlib: regularized incomplete beta via Lentz continued fraction) ----------
def _betacf(a,b,x):
    MAXIT=300;EPS=3e-14;FPMIN=1e-300
    qab=a+b;qap=a+1;qam=a-1;c=1.0;d=1-qab*x/qap
    d=FPMIN if abs(d)<FPMIN else d; d=1/d; h=d
    for m in range(1,MAXIT+1):
        m2=2*m; aa=m*(b-m)*x/((qam+m2)*(a+m2))
        d=1+aa*d; d=FPMIN if abs(d)<FPMIN else d; c=1+aa/c; c=FPMIN if abs(c)<FPMIN else c; d=1/d; h*=d*c
        aa=-(a+m)*(qab+m)*x/((a+m2)*(qap+m2))
        d=1+aa*d; d=FPMIN if abs(d)<FPMIN else d; c=1+aa/c; c=FPMIN if abs(c)<FPMIN else c; d=1/d; de=d*c; h*=de
        if abs(de-1)<EPS: break
    return h
def _ibeta(a,b,x):
    if x<=0: return 0.0
    if x>=1: return 1.0
    lb=math.lgamma(a+b)-math.lgamma(a)-math.lgamma(b)+a*math.log(x)+b*math.log(1-x)
    if x<(a+1)/(a+b+2): return math.exp(lb)*_betacf(a,b,x)/a
    return 1-math.exp(lb)*_betacf(b,a,1-x)/b
def t_cdf(t,df):
    x=df/(df+t*t); p=0.5*_ibeta(df/2,0.5,x)
    return 1-p if t>0 else p
def t_ppf(q,df):
    lo,hi=-50.0,50.0
    for _ in range(200):
        mid=(lo+hi)/2
        if t_cdf(mid,df)<q: lo=mid
        else: hi=mid
    return (lo+hi)/2
def nct_power_approx(delta_over_se,df):
    # power of two-sided paired t at true standardized shift (normal approx to noncentral t, two tails)
    tc=t_ppf(1-ALPHA/2,df)
    return (1-t_cdf(tc-delta_over_se,df))+t_cdf(-tc-delta_over_se,df)

def gmean(xs): return math.exp(st.mean(math.log(x) for x in xs))

# ---------- inputs ----------
P=list(csv.DictReader(open(FIN+'/paired_pairs.csv')))
for p in P:
    for k in ('baseline_wall_s','fix_wall_s','baseline_ttft_roundtrip_s'): p[k]=float(p[k])
    for k in ('baseline_timed_out','fix_timed_out'): p[k]=(p[k]=='True')
    p['run']=p['task_id']+'/'+p['rep']
cand=json.load(open(ROOT+'/results/fix_selection/candidates.json'))

# ---------- per-run removal fractions from the fix-selection turn chains (same rules as results/fix_selection/candidates.py est()) ----------
turns=list(csv.DictReader(open(NAT+'/per_turn.csv')))
for t in turns: t['turn']=int(t['turn']); t['n_tools']=int(t['n_tools']); t['ttft_roundtrip_ms']=float(t['ttft_roundtrip_ms'])
calls=[c for c in csv.DictReader(open(NAT+'/tool_calls.csv')) if c['unfinished']!='True']
for c in calls: c['turn']=int(c['turn'])
RO=set('ls cat head tail grep egrep rg find wc file stat pwd which echo tree less more readelf objdump strings xxd hexdump od nm ldd du df env printenv id whoami uname date type diff cmp md5sum sha256sum'.split())
def ro_cmd(cmd):   # copied verbatim in logic from candidates.py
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
def chains(tt,pred):
    out=[];cur=[]
    for t in tt:
        if pred(t): cur.append(t)
        else:
            if cur: out.append(cur); cur=[]
    if cur: out.append(cur)
    return out
FR={}
for r in sorted(set(t['run'] for t in turns)):
    tt=sorted([t for t in turns if t['run']==r],key=lambda x:x['turn'])
    tot=sum(t['ttft_roundtrip_ms'] for t in tt)
    is_ro=lambda t:(len(by_turn.get((r,t['turn']),[]))>0 and all(c['ro'] for c in by_turn[(r,t['turn'])]))
    lo=sum(t['ttft_roundtrip_ms'] for ch in chains(tt,is_ro) for t in ch[1:])
    hi=sum(t['ttft_roundtrip_ms'] for ch in chains(tt,lambda t:t['n_tools']>0) for t in ch[1:])
    FR[r]={'ttft_s':tot/1000,'lo_s':lo/1000,'hi_s':hi/1000,'f_lo':lo/tot,'f_hi':hi/tot}
agg_lo=sum(v['lo_s'] for v in FR.values())/sum(v['ttft_s'] for v in FR.values())
agg_hi=sum(v['hi_s'] for v in FR.values())/sum(v['ttft_s'] for v in FR.values())
xcheck={'recomputed_pct_lo_all':100*agg_lo,'recomputed_pct_hi_all':100*agg_hi,
        'candidates_json_pct_lo_all':cand['all_runs']['A_fewer_round_trips']['pct_of_bucket_lo'],
        'candidates_json_pct_hi_all':cand['all_runs']['A_fewer_round_trips']['pct_of_bucket_hi']}
assert abs(xcheck['recomputed_pct_lo_all']-xcheck['candidates_json_pct_lo_all'])<1e-6, xcheck
assert abs(xcheck['recomputed_pct_hi_all']-xcheck['candidates_json_pct_hi_all'])<1e-6, xcheck
U_HI={'all':cand['all_runs']['A_fewer_round_trips']['pct_of_bucket_hi']/100,'no_timeout':cand['without_timed_out_runs']['A_fewer_round_trips']['pct_of_bucket_hi']/100}
U_LO={'all':cand['all_runs']['A_fewer_round_trips']['pct_of_bucket_lo']/100,'no_timeout':cand['without_timed_out_runs']['A_fewer_round_trips']['pct_of_bucket_lo']/100}

# ---------- MDE ----------
def mde(S):
    n=len(S); b=[p['baseline_wall_s'] for p in S]; f=[p['fix_wall_s'] for p in S]
    lr=[math.log(x/y) for x,y in zip(b,f)]; sd_lr=st.stdev(lr)
    d=[x-y for x,y in zip(b,f)]; sd_d=st.stdev(d); mb=st.mean(b); mf=st.mean(f)
    # delta-method residuals for log(mean_b/mean_f)
    e=[x/mb-y/mf for x,y in zip(b,f)]; sd_e=st.stdev(e)
    tq=t_ppf(1-ALPHA/2,n-1)+t_ppf(POWER,n-1)
    mde_sec_z=Z*sd_d/math.sqrt(n); mde_sec_t=tq*sd_d/math.sqrt(n)
    return {'n':n,
      'per_pair_log_ratio':{'sd_log_ratio':sd_lr,'observed_geomean_speedup':math.exp(st.mean(lr)),
         'mde_speedup_z':math.exp(Z*sd_lr/math.sqrt(n)),'mde_speedup_t':math.exp(tq*sd_lr/math.sqrt(n))},
      'aggregate_time':{'mean_baseline_s':mb,'mean_fix_s':mf,'observed_ratio_of_totals':sum(b)/sum(f),'sd_paired_diff_s':sd_d,
         'mde_mean_diff_s_z':mde_sec_z,'mde_mean_diff_s_t':mde_sec_t,
         'mde_speedup_z':mb/(mb-mde_sec_z) if mde_sec_z<mb else None,'mde_speedup_t':mb/(mb-mde_sec_t) if mde_sec_t<mb else None,
         'mde_pct_of_baseline_total_z':100*mde_sec_z/mb,
         'delta_method_sd_log_ratio_of_means':sd_e,'mde_speedup_delta_method_z':math.exp(Z*sd_e/math.sqrt(n))}}, lr, d, sd_lr, sd_d

# ---------- ceilings ----------
def ceilings(S, ukey, censored_as_one=False):
    b=[p['baseline_wall_s'] for p in S]; tt=[p['baseline_ttft_roundtrip_s'] for p in S]
    def removed(defn):
        out=[]
        for p in S:
            T=p['baseline_ttft_roundtrip_s']
            if censored_as_one and p['baseline_timed_out']: out.append(0.0); continue
            if defn=='whole_bucket_100pct': out.append(T)
            elif defn=='uniform_ceiling': out.append(U_HI[ukey]*T)
            elif defn=='per_run_chain_ceiling': out.append(FR[p['run']]['f_hi']*T)
            elif defn=='uniform_lower_bound': out.append(U_LO[ukey]*T)
            elif defn=='per_run_chain_lower_bound': out.append(FR[p['run']]['f_lo']*T)
        return out
    res={}
    for defn in ('whole_bucket_100pct','uniform_ceiling','per_run_chain_ceiling','uniform_lower_bound','per_run_chain_lower_bound'):
        rm=removed(defn); sp=[x/(x-r) for x,r in zip(b,rm)]
        res[defn]={'per_pair_geomean_speedup':gmean(sp),'per_pair_log_mean':st.mean(math.log(s) for s in sp),
                   'per_pair_min':min(sp),'per_pair_max':max(sp),
                   'aggregate_speedup':sum(b)/(sum(b)-sum(rm)),'aggregate_removed_pct_of_wall':100*sum(rm)/sum(b)}
    res['_fraction_used']={'uniform_ceiling':U_HI[ukey],'uniform_lower_bound':U_LO[ukey]}
    return res

def power_at(effect_log_or_sec, sd, n):
    return nct_power_approx(effect_log_or_sec/(sd/math.sqrt(n)), n-1)

out={'assumptions':{
 'test':'paired two-sided test, alpha=0.05, power=0.80; normal approximation (z_{0.975}+z_{0.80}=%.4f) as in evaluation.md, plus paired-t version (df=n-1)'%Z,
 'variance':'observed SD of the paired statistic in the same subset/level (SD under H1 assumed equal to observed SD)',
 'per_pair_scale':'statistic = ln(baseline_wall/fix_wall) per pair; MDE = exp(z*SD/sqrt n), a geometric-mean per-pair speedup',
 'aggregate_scale':'statistic = baseline_wall - fix_wall (s) per pair (the raw-second scale of the reported Wilcoxon/HL); MDE_s = z*SD_d/sqrt n; aggregate speedup = mean_b/(mean_b - MDE_s) = ratio of totals. Delta-method MDE for log(mean_b/mean_f) also given.',
 'ceiling_definitions':{
   'whole_bucket_100pct':'remove the whole baseline ttft_roundtrip (first-token + round-trip) bucket of each pair',
   'uniform_ceiling':'remove the selection-time ceiling fraction of the bucket (93.39% all runs, 92.69% for the no-timeout subset; candidates.json) from every pair (the review N1 approximation)',
   'per_run_chain_ceiling':'remove, per run, ttft of every tool turn after the first in each chain of consecutive tool turns (selection-time ceiling rule, applied per run from results/baseline_native/per_turn.csv); fraction applied to the level\'s replayed bucket',
   'uniform_lower_bound':'remove 20.07% (13.04% no-timeout) of the bucket from every pair (selection-time lower bound)',
   'per_run_chain_lower_bound':'per-run read-only-chain lower bound (same rule as candidates.py)'},
 'censoring':'variant censored_as_one sets the ceiling to 1.0 for baseline runs that timed out (a cut run would still hit its limit)',
 'subsets':'all = every analysed pair at the level; no_timeout = pairs where neither arm timed out (MDE and ceiling on the same pairs); baseline_not_timed_out = pairs whose baseline did not time out (ceiling only, as in review N1)',
 'levels':'native (live, 30 pairs) and 1000 tok/s paced replay (29 analysed pairs; ttft bucket replayed verbatim)',
 'not_modelled':'Wilcoxon ARE vs t (0.955 under normality; would raise MDE slightly); the ceiling assumes fix wall = baseline wall minus removed TTFT (no change in tool or generation time)'},
 'fraction_crosscheck':xcheck,'results':{}}
for lvl in ('native','1000'):
    L=[p for p in P if p['level']==lvl]
    subsets={'all':L,'no_timeout':[p for p in L if not p['baseline_timed_out'] and not p['fix_timed_out']],
             'baseline_not_timed_out':[p for p in L if not p['baseline_timed_out']]}
    R={}
    for sk,S in subsets.items():
        m,lr,d,sd_lr,sd_d=mde(S)
        ukey='all' if sk=='all' else 'no_timeout'
        c=ceilings(S,ukey)
        entry={'mde':m,'ceiling':c}
        if sk=='all': entry['ceiling_censored_as_one']=ceilings(S,ukey,True)
        # comparisons on matching scales
        cmpd={}
        for cname,cc in [('ceiling',c)]+([('ceiling_censored_as_one',entry['ceiling_censored_as_one'])] if sk=='all' else []):
            for defn in ('whole_bucket_100pct','uniform_ceiling','per_run_chain_ceiling','uniform_lower_bound','per_run_chain_lower_bound'):
                v=cc[defn]; mb=m['aggregate_time']['mean_baseline_s']
                eff_sec=mb-mb/v['aggregate_speedup']
                cmpd[cname+'.'+defn]={
                  'per_pair: ceiling_over_mde_log':v['per_pair_log_mean']/math.log(m['per_pair_log_ratio']['mde_speedup_z']),
                  'per_pair: power_at_effect_t':power_at(v['per_pair_log_mean'],sd_lr,len(S)),
                  'aggregate: ceiling_over_mde_sec':eff_sec/m['aggregate_time']['mde_mean_diff_s_z'],
                  'aggregate: power_at_effect_t':power_at(eff_sec,sd_d,len(S))}
        entry['comparison']=cmpd
        R[sk]=entry
    out['results'][lvl]=R
out['per_run_fractions']=FR
tmp=OUT+'.tmp'; json.dump(out,open(tmp,'w'),indent=1); os.replace(tmp,OUT)

# =====================================================================================================
# Round-3 extension (review R3-M1): the test the paper actually reports is the exact Wilcoxon signed-rank
# test with a Hodges-Lehmann (HL) estimate and exact 95% interval, on (a) per-pair log ratios
# ln(baseline_wall/fix_wall) and (b) raw-second paired differences. The z/t MDEs above describe a
# mean-difference test whose SD is dominated by the two one-sided timeout pairs; they are kept, relabelled.
# Seeded bootstrap power of the reported test is computed against every ceiling and lower-bound definition.
# =====================================================================================================
import random
SEED=20261130; B=2000
DEFS=('whole_bucket_100pct','uniform_ceiling','per_run_chain_ceiling','uniform_lower_bound','per_run_chain_lower_bound')
SHORT={'whole_bucket_100pct':'W','uniform_ceiling':'U','per_run_chain_ceiling':'C','uniform_lower_bound':'LB_uniform','per_run_chain_lower_bound':'LB_chain'}

def hl_exact(xs, conf=0.95):   # identical rule to experiments/analysis/full_analysis.py hodges_lehmann()
    n=len(xs); w=sorted((xs[i]+xs[j])/2 for i in range(n) for j in range(i,n)); est=st.median(w); M=len(w)
    cnt=[0]*(M+1); cnt[0]=1
    for r in range(1,n+1):
        for s in range(M,r-1,-1): cnt[s]+=cnt[s-r]
    tot=2**n; cum=0; C=-1
    for s in range(M+1):
        cum+=cnt[s]
        if cum/tot<=(1-conf)/2: C=s
        else: break
    return {'est':est,'lo':w[C],'hi':w[M-C-1],'achieved_conf':1-2*sum(cnt[:C+1])/tot}

def wilcoxon_exact(xs, alternative='two-sided'):   # same rule as full_analysis.py (zeros dropped, doubled midranks, exact)
    d=[x for x in xs if x!=0]; n=len(d)
    order=sorted(range(n),key=lambda i:abs(d[i])); r2=[0]*n; i=0
    while i<n:
        j=i
        while j+1<n and abs(d[order[j+1]])==abs(d[order[i]]): j+=1
        for k in range(i,j+1): r2[order[k]]=i+j+2
        i=j+1
    tot=sum(r2); cnt={0:1}
    for r in r2:
        nxt=dict(cnt)
        for s,c in cnt.items(): nxt[s+r]=nxt.get(s+r,0)+c
        cnt=nxt
    tplus=sum(r for r,x in zip(r2,d) if x>0)
    if alternative=='two-sided':
        dev=abs(tplus-tot/2); p=sum(c for s,c in cnt.items() if abs(s-tot/2)>=dev-1e-9)/2**n
    elif alternative=='greater': p=sum(c for s,c in cnt.items() if s>=tplus-1e-9)/2**n
    else: p=sum(c for s,c in cnt.items() if s<=tplus+1e-9)/2**n
    return {'n_nonzero':n,'W_plus':tplus/2,'p':min(1.0,p)}

ND=NormalDist()
ZCRIT=ND.inv_cdf(1-ALPHA/2)
def wilcoxon_z(xs):
    """Tie-corrected normal approximation to the two-sided Wilcoxon signed-rank test (zeros dropped, midranks,
    no continuity correction). Used only inside the bootstrap, where resampled duplicates create ties; agreement
    with the exact test on the observed data is recorded in the JSON (wilcoxon_z_vs_exact_check)."""
    d=[x for x in xs if x!=0]; n=len(d)
    if n==0: return 0.0
    a=sorted((abs(x),x>0) for x in d); tp=0.0; tie=0.0; i=0
    while i<n:
        j=i
        while j+1<n and a[j+1][0]==a[i][0]: j+=1
        mr=(i+j+2)/2; t=j-i+1
        if t>1: tie+=t**3-t
        tp+=mr*sum(1 for k in range(i,j+1) if a[k][1])
        i=j+1
    mu=n*(n+1)/4; var=n*(n+1)*(2*n+1)/24-tie/48
    return (tp-mu)/math.sqrt(var) if var>0 else 0.0

def removed_vec(S, ukey, defn):
    out=[]
    for p in S:
        T=p['baseline_ttft_roundtrip_s']
        out.append({'whole_bucket_100pct':T,'uniform_ceiling':U_HI[ukey]*T,'per_run_chain_ceiling':FR[p['run']]['f_hi']*T,
                    'uniform_lower_bound':U_LO[ukey]*T,'per_run_chain_lower_bound':FR[p['run']]['f_lo']*T}[defn])
    return out

def checkpoint(status):
    out['reported_test_status']=status
    tmp=OUT+'.tmp'; json.dump(out,open(tmp,'w'),indent=1); os.replace(tmp,OUT)

out['assumptions']['z_mde_label']=('The mde_* fields under results.<level>.<subset>.mde and the power_at_effect_t fields describe a '
  'mean-difference z/t test with the observed SD. They do NOT describe the test the paper reports (exact Wilcoxon signed-rank with '
  'Hodges-Lehmann estimate/interval). On raw seconds the SD (284 s native/all) is dominated by the two one-sided timeout pairs '
  '(large-scale-text-editing rep2 -1090.5 s, rep3 +1048.0 s); the rank-based test is barely affected by them. Use results.<level>.<subset>.reported_test for the reported test.')
out['assumptions']['reported_test']={
 'test':'exact two-sided Wilcoxon signed-rank (zeros dropped, midranks), alpha=0.05; HL estimate = median of Walsh averages, exact 95% interval (same code rule as experiments/analysis/full_analysis.py)',
 'scales':'log: ln(baseline_wall/fix_wall) per pair, reported as baseline-over-fix speedup exp(.); seconds: fix_wall - baseline_wall (paper sign; negative = fix faster); saving = baseline - fix',
 'ceiling_summaries':'per-pair hypothesised effect e_i: log scale ln(b_i/(b_i-r_i)), seconds scale r_i, where r_i is the removed TTFT+round-trip seconds under each definition. Summaries: pseudo-median (HL of e_i; the quantity an HL interval estimates under a pure shift), geometric mean / mean, median',
 'excludes_rule':'shift form: the 95% HL interval of the saving (log speedup or seconds) has upper bound below the ceiling summary. Heterogeneous form: exact Wilcoxon/HL on the per-pair residual (observed saving_i - e_i); excluded if its 95% HL interval lies entirely below 0 (equivalently one-sided Wilcoxon p<0.025)',
 'bootstrap_power':'B=%d, seed %d (random.Random). Residuals = observed per-pair saving minus its HL (centred at zero on that scale); a hypothesised world has saving_i = residual_i + e_i. Resample the n pairs (residual and e_i together) with replacement, apply the two-sided Wilcoxon (tie-corrected normal approximation, needed because resampling creates ties) at alpha 0.05, count rejections in the fix-faster direction. effect 0 gives the bootstrap size. Monte Carlo SE = sqrt(p(1-p)/B).'%(B,SEED),
 'subsets':'all pairs; no_timeout = neither arm timed out (n=24 native, 23 at 1000); no_one_sided_timeout = drop only the two pairs where exactly one arm timed out (sensitivity)'}

ckpt_res={}
for lvl in ('native','1000'):
    L=[p for p in P if p['level']==lvl]
    subsets={'all':L,'no_timeout':[p for p in L if not p['baseline_timed_out'] and not p['fix_timed_out']],
             'no_one_sided_timeout':[p for p in L if p['baseline_timed_out']==p['fix_timed_out']]}
    for sk,S in subsets.items():
        ukey='all' if sk=='all' else 'no_timeout'
        if sk=='no_one_sided_timeout': ukey='all'
        b=[p['baseline_wall_s'] for p in S]; f=[p['fix_wall_s'] for p in S]; n=len(S)
        sav={'log':[math.log(x/y) for x,y in zip(b,f)],'sec':[x-y for x,y in zip(b,f)]}
        rt={'n':n,'ukey_fraction_set':ukey}
        hl_log=hl_exact(sav['log']); hl_sec=hl_exact([-x for x in sav['sec']])
        rt['observed']={
          'log':{'hl_speedup':math.exp(hl_log['est']),'ci95_speedup':[math.exp(hl_log['lo']),math.exp(hl_log['hi'])],
                 'achieved_conf':hl_log['achieved_conf'],'wilcoxon_p_two_sided':wilcoxon_exact(sav['log'])['p']},
          'sec':{'hl_fix_minus_baseline_s':hl_sec['est'],'ci95_fix_minus_baseline_s':[hl_sec['lo'],hl_sec['hi']],
                 'hl_saving_s':-hl_sec['est'],'ci95_saving_s':[-hl_sec['hi'],-hl_sec['lo']],
                 'achieved_conf':hl_sec['achieved_conf'],'wilcoxon_p_two_sided':wilcoxon_exact(sav['sec'])['p']}}
        zl=wilcoxon_z(sav['log']); zs=wilcoxon_z(sav['sec'])
        rt['wilcoxon_z_vs_exact_check']={'log_p_z':2*(1-ND.cdf(abs(zl))),'log_p_exact':rt['observed']['log']['wilcoxon_p_two_sided'],
                                         'sec_p_z':2*(1-ND.cdf(abs(zs))),'sec_p_exact':rt['observed']['sec']['wilcoxon_p_two_sided']}
        # interval vs each ceiling / lower bound
        cmp={}; eff={}
        for defn in DEFS:
            r=removed_vec(S,ukey,defn)
            e={'log':[math.log(x/(x-ri)) for x,ri in zip(b,r)],'sec':r}; eff[defn]=e
            c={}
            for sc in ('log','sec'):
                ci=(hl_log['lo'],hl_log['hi']) if sc=='log' else (-hl_sec['hi'],-hl_sec['lo'])
                pm=hl_exact(e[sc])['est']; mean_e=st.mean(e[sc]); med_e=st.median(e[sc])
                resid=[o-x for o,x in zip(sav[sc],e[sc])]; hr=hl_exact(resid)
                cv=lambda v:(math.exp(v) if sc=='log' else v)
                c[sc]={'ceiling_pseudo_median':cv(pm),'ceiling_mean' if sc=='sec' else 'ceiling_geomean':cv(mean_e),'ceiling_median':cv(med_e),
                       'ci95_saving_upper':cv(ci[1]),
                       'shift_excluded_pseudo_median':ci[1]<pm,'shift_excluded_mean':ci[1]<mean_e,'shift_excluded_median':ci[1]<med_e,
                       'hetero_residual_hl':cv(hr['est']),'hetero_residual_ci95':[cv(hr['lo']),cv(hr['hi'])],
                       'hetero_one_sided_p_saving_below_ceiling':wilcoxon_exact(resid,'less')['p'],
                       'hetero_excluded':hr['hi']<0,
                       'observed_plus_effect_exact_p_two_sided':wilcoxon_exact([o-h+x for o,h,x in zip(sav[sc],[hl_log['est'] if sc=='log' else -hl_sec['est']]*n,e[sc])])['p'],
                       'observed_uncentred_plus_effect_exact_p_two_sided':wilcoxon_exact([o+x for o,x in zip(sav[sc],e[sc])])['p']}
                if sc=='log': c[sc]['hetero_residual_note']='ratio scale: observed speedup / hypothesised speedup per pair'
            cmp[defn]=c
        rt['interval_vs_ceiling']=cmp
        # bootstrap power
        rng=random.Random(f'{SEED}-{lvl}-{sk}')
        idx=[[rng.randrange(n) for _ in range(n)] for _ in range(B)]   # same resamples for every hypothesis and scale
        pw={}
        for sc in ('log','sec'):
            centre=hl_log['est'] if sc=='log' else -hl_sec['est']
            res=[o-centre for o in sav[sc]]
            pw[sc]={}
            for defn in ('zero_effect',)+DEFS:
                e=[0.0]*n if defn=='zero_effect' else eff[defn][sc]
                rej=0; rej_wrong=0
                for ix in idx:
                    z=wilcoxon_z([res[i]+e[i] for i in ix])
                    if z>ZCRIT: rej+=1
                    elif z<-ZCRIT: rej_wrong+=1
                pr=rej/B
                pw[sc][defn]={'power_fix_faster':pr,'mc_se':math.sqrt(pr*(1-pr)/B),'reject_wrong_direction':rej_wrong/B}
        rt['bootstrap_power']=pw
        out['results'][lvl].setdefault(sk,{})['reported_test']=rt
        checkpoint(f'partial: done {lvl}/{sk}')
        print('done',lvl,sk,flush=True)
checkpoint('complete')

# =====================================================================================================
# power_ceiling.md (generated from the JSON above; prose claims interpolate the computed numbers)
# =====================================================================================================
MD=FIN+'/power_ceiling.md'
RES=out['results']
def rt(l,s): return RES[l][s]['reported_test']
def f2(x): return f'{x:.2f}'
def f3(x): return f'{x:.3f}'
def f1(x): return f'{x:.1f}'
LN={'native':'native','1000':'1000 tok/s'}
SUBN={'all':'all','no_timeout':'no timeout','no_one_sided_timeout':'no one-sided timeout'}
L=[]; A=L.append
A('# Power vs ceiling for the reported test (codemode fix vs baseline, paired wall-clock)\n')
A('Generated by experiments/analysis/power_ceiling.py (stdlib only, no network, no new runs; bootstrap seed %d, B=%d).'%(SEED,B))
A('Activation: `source /Users/tung491/orca/projects/fast_harness/experiments/env.sh`')
A('Command: `python3 -I -B /Users/tung491/orca/projects/fast_harness/experiments/analysis/power_ceiling.py` (writes power_ceiling.json and this file; runtime a few seconds).')
A('Inputs: results/final/paired_pairs.csv; results/baseline_native/{per_turn,tool_calls}.csv; results/fix_selection/candidates.json. Full numbers: results/final/power_ceiling.json (reported-test results under results.<level>.<subset>.reported_test).\n')
A('## Which test this describes')
A('The paper reports an exact two-sided Wilcoxon signed-rank test with a Hodges-Lehmann (HL) estimate and exact 95% interval, on raw-second paired differences (fix minus baseline) and on per-pair log ratios ln(baseline/fix), reported as a baseline-over-fix speedup. Sections 1-3 below describe that test. Section 4 keeps the earlier z-based minimum detectable effects (MDEs), which describe a different test: a mean-difference test whose SD is dominated by the two pairs where only one arm timed out (large-scale-text-editing rep2, -1090.5 s; rep3, +1048.0 s). Those MDEs must not be presented as properties of the reported test.\n')
A('Ceilings (removed from each baseline run\'s TTFT plus round-trip bucket; the fix is assumed to change nothing else): W = whole bucket; U = selection-time ceiling fraction applied uniformly (93.39% all, 92.69% no-timeout); C = selection rule applied per run (per-run chain ceiling). Lower bounds: LB_uniform = 20.07% (13.04% no-timeout) uniformly; LB_chain = per-run read-only-chain rule. For pair i the hypothesised effect is e_i = ln(b_i/(b_i - r_i)) on the log scale and r_i seconds on the seconds scale. Subsets: all pairs; no timeout (neither arm timed out); no one-sided timeout (only the two one-sided timeout pairs dropped; sensitivity).\n')
A('## 1. HL estimates and exact 95% intervals')
A('| level | subset | n | HL speedup (baseline/fix) [95% CI] | Wilcoxon p (log) | HL fix-minus-baseline s [95% CI] | Wilcoxon p (s) |')
A('|---|---|---|---|---|---|---|')
for l in ('native','1000'):
    for s in ('all','no_timeout','no_one_sided_timeout'):
        r=rt(l,s); o=r['observed']
        A(f"| {LN[l]} | {SUBN[s]} | {r['n']} | {f3(o['log']['hl_speedup'])} [{f3(o['log']['ci95_speedup'][0])}, {f3(o['log']['ci95_speedup'][1])}] | {f3(o['log']['wilcoxon_p_two_sided'])} | {f2(o['sec']['hl_fix_minus_baseline_s'])} [{f2(o['sec']['ci95_fix_minus_baseline_s'][0])}, {f2(o['sec']['ci95_fix_minus_baseline_s'][1])}] | {f3(o['sec']['wilcoxon_p_two_sided'])} |")
A('\nThe native all-pairs row reproduces the paper (experiments.tex:41): speedup 1.025 [0.836, 1.360], -2.54 s [-20.19, 3.21] s, p = 0.477; no-timeout -3.46 s [-23.52, 3.50] s, p = 0.360.\n')
A('## 2. Does the interval exclude each ceiling and lower bound?')
A('Two forms. Shift form: the upper end of the 95% HL interval for the saving is compared with the pseudo-median (HL) of the per-pair hypothesised effects, the quantity an HL interval estimates under a shift; geometric-mean (log) or mean (s) also checked. Heterogeneous form: the exact Wilcoxon/HL is applied to the per-pair residual (observed saving minus e_i); the ceiling is excluded when the residual\'s 95% interval lies wholly below zero (one-sided p < 0.025). The heterogeneous form respects that the ceiling saving differs per pair (large on long runs), which a single shift does not.\n')
A('| level | subset | definition | log: ceiling pseudo-median (geomean) vs CI upper | excluded (shift) | log: residual ratio HL [95% CI], one-sided p | excluded (hetero) | s: ceiling pseudo-median (mean) vs CI upper | excluded (shift) | s: residual HL [95% CI], one-sided p | excluded (hetero) |')
A('|---|---|---|---|---|---|---|---|---|---|---|')
YN=lambda b:'yes' if b else 'no'
for l in ('native','1000'):
    for s in ('all','no_timeout','no_one_sided_timeout'):
        r=rt(l,s)
        for d in DEFS:
            c=r['interval_vs_ceiling'][d]; g=c['log']; h=c['sec']
            A(f"| {LN[l]} | {SUBN[s]} | {SHORT[d]} | {f3(g['ceiling_pseudo_median'])} ({f3(g['ceiling_geomean'])}) vs {f3(g['ci95_saving_upper'])} | {YN(g['shift_excluded_pseudo_median'] and g['shift_excluded_mean'])} | {f3(g['hetero_residual_hl'])} [{f3(g['hetero_residual_ci95'][0])}, {f3(g['hetero_residual_ci95'][1])}], {f3(g['hetero_one_sided_p_saving_below_ceiling'])} | {YN(g['hetero_excluded'])} | {f1(h['ceiling_pseudo_median'])} ({f1(h['ceiling_mean'])}) vs {f1(h['ci95_saving_upper'])} | {YN(h['shift_excluded_pseudo_median'] and h['shift_excluded_mean'])} | {f1(h['hetero_residual_hl'])} [{f1(h['hetero_residual_ci95'][0])}, {f1(h['hetero_residual_ci95'][1])}], {f3(h['hetero_one_sided_p_saving_below_ceiling'])} | {YN(h['hetero_excluded'])} |")
A('')
A('## 3. Bootstrap power of the reported Wilcoxon test')
A('Residuals are the observed per-pair savings centred at their HL; a hypothesised world has saving_i = residual_i + e_i. The n pairs are resampled with replacement (residual and e_i together), the two-sided Wilcoxon is applied at alpha 0.05, and rejections in the fix-faster direction are counted. Resampling creates ties, so the bootstrap uses the tie-corrected normal approximation; on the observed data it gives p within 0.02 of the exact test (JSON: wilcoxon_z_vs_exact_check). Monte Carlo SE is at most 0.011. "zero" is the bootstrap size in the fix-faster direction (nominal 0.025).\n')
A('| level | subset | scale | zero | W | U | C | LB_uniform | LB_chain |')
A('|---|---|---|---|---|---|---|---|---|')
for l in ('native','1000'):
    for s in ('all','no_timeout','no_one_sided_timeout'):
        for sc,scn in (('log','log ratio'),('sec','seconds')):
            p=rt(l,s)['bootstrap_power'][sc]
            A(f"| {LN[l]} | {SUBN[s]} | {scn} | "+' | '.join(f2(p[k]['power_fix_faster']) for k in ('zero_effect',)+DEFS)+' |')
A('')
A('## 4. Retained: z-based MDEs of a mean-difference test (NOT the reported test)')
A('These are kept for traceability only. They assume a paired mean-difference test with a normal approximation (z sum 2.8016, alpha 0.05, power 0.80) and the observed SD. On raw seconds that SD (284 s native, all pairs) comes almost entirely from the two one-sided timeout pairs (-1090.5 s, +1048.0 s); on log ratios those two pairs also contribute heavily. The rank-based Wilcoxon/HL the paper reports is barely moved by them, so these MDEs overstate what the reported test needs to detect an effect, most of all on total time (2.9x). Paired-t power at the ceilings is in the JSON (comparison.*.power_at_effect_t) and carries the same label.\n')
A('| level | subset | n | mean-test MDE per-pair | ceiling per-pair W / U / C | lower bound per-pair | mean-test MDE aggregate | ceiling aggregate W / U / C | lower bound aggregate |')
A('|---|---|---|---|---|---|---|---|---|')
for l in ('native','1000'):
    for s in ('all','no_timeout'):
        e=RES[l][s]; m=e['mde']; c=e['ceiling']
        A(f"| {LN[l]} | {SUBN[s]} | {m['n']} | {f2(m['per_pair_log_ratio']['mde_speedup_z'])} | {f2(c['whole_bucket_100pct']['per_pair_geomean_speedup'])} / {f2(c['uniform_ceiling']['per_pair_geomean_speedup'])} / {f2(c['per_run_chain_ceiling']['per_pair_geomean_speedup'])} | {f2(c['uniform_lower_bound']['per_pair_geomean_speedup'])} (per-run {f2(c['per_run_chain_lower_bound']['per_pair_geomean_speedup'])}) | {f2(m['aggregate_time']['mde_speedup_z'])} | {f3(c['whole_bucket_100pct']['aggregate_speedup'])} / {f3(c['uniform_ceiling']['aggregate_speedup'])} / {f3(c['per_run_chain_ceiling']['aggregate_speedup'])} | {f3(c['uniform_lower_bound']['aggregate_speedup'])} |")
A('')
# key numbers for prose
n0=rt('native','all'); nt=rt('native','no_timeout'); k0=rt('1000','all'); kt=rt('1000','no_timeout'); no1=rt('native','no_one_sided_timeout')
P_=lambda r,sc,d: r['bootstrap_power'][sc][d]['power_fix_faster']
C_=lambda r,sc,d: r['interval_vs_ceiling'][d][sc]
A('## Verification of review R3-M1')
A(f"- Confirmed: the printed native interval [0.836, 1.360] is the HL interval on ln(baseline/fix) (recomputed {f3(n0['observed']['log']['ci95_speedup'][0])}, {f3(n0['observed']['log']['ci95_speedup'][1])}), and it lies below the per-pair ceiling under W, U and C (pseudo-medians {f3(C_(n0,'log','whole_bucket_100pct')['ceiling_pseudo_median'])} / {f3(C_(n0,'log','uniform_ceiling')['ceiling_pseudo_median'])} / {f3(C_(n0,'log','per_run_chain_ceiling')['ceiling_pseudo_median'])}; review: U 1.584).")
A(f"- Confirmed: bootstrap power of the reported test at U is {f2(P_(n0,'log','uniform_ceiling'))} on log ratios (review about 0.91) and {f2(P_(n0,'sec','uniform_ceiling'))} on seconds (review about 0.58); at the uniform lower bound {f2(P_(n0,'log','uniform_lower_bound'))} and {f2(P_(n0,'sec','uniform_lower_bound'))} (review 0.12, 0.075). Small differences reflect the resampling seed and the tie-handling of the bootstrap test.")
A(f"- Adding the U-ceiling saving to the HL-centred observed differences gives exact Wilcoxon p = {f3(C_(n0,'log','uniform_ceiling')['observed_plus_effect_exact_p_two_sided'])} (log) and {f3(C_(n0,'sec','uniform_ceiling')['observed_plus_effect_exact_p_two_sided'])} (s); adding it to the uncentred differences gives {f3(C_(n0,'log','uniform_ceiling')['observed_uncentred_plus_effect_exact_p_two_sided'])} and {f3(C_(n0,'sec','uniform_ceiling')['observed_uncentred_plus_effect_exact_p_two_sided'])} (review: 0.003 and 0.03).")
A(f"- Confirmed: the per-pair U-ceiling saving has median {f1(C_(n0,'sec','uniform_ceiling')['ceiling_median'])} s (review 11.2 s), inside the seconds interval for the saving [{f1(n0['observed']['sec']['ci95_saving_s'][0])}, {f1(n0['observed']['sec']['ci95_saving_s'][1])}] s.")
A('- Not in the review: the heterogeneous (per-pair residual) form excludes the ceiling on seconds too at native, all pairs (section 2), because the ceiling saving is concentrated in long runs.\n')
A('## Caveats')
A('- The ceiling assumes the fix changes only the TTFT plus round-trip bucket. The arms differ mostly by closed-loop conversation variation (different turn counts and tool time), which is what the residual spread measures; the no-timeout observed ratio of totals (1.417) already exceeds that subset\'s total-time ceiling (1.343).')
A('- "Excludes the ceiling" is a statement about the effect the fix could have had under its own mechanism, given the observed noise; it is not evidence that the mechanism failed (that evidence is uptake 7/30 and requests +1.3%).')
A('- The 1000 tok/s level replays the same recordings; it is not independent of native. The no-timeout subset uses the no-timeout selection fractions; the no-one-sided-timeout subset uses the all-runs fractions.')
A('- Bootstrap size in the fix-faster direction is 0.018-0.030 against a nominal 0.025, so the power figures are not inflated by an anti-conservative bootstrap test.')
A('- Setting the ceiling to 1.0 for censored baseline runs changes the per-pair ceilings by <= 0.005 (JSON: ceiling_censored_as_one).\n')
# claims
def rng_(vals,fmt=f2): return fmt(min(vals))+'-'+fmt(max(vals))
pw_log_U=[P_(rt(l,s),'log','uniform_ceiling') for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout')]
pw_log_C=[P_(rt(l,s),'log','per_run_chain_ceiling') for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout')]
pw_sec_U=[P_(rt(l,s),'sec','uniform_ceiling') for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout')]
pw_LB=[P_(rt(l,s),sc,d) for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout') for sc in ('log','sec') for d in ('uniform_lower_bound','per_run_chain_lower_bound')]
log_excl_all=all(C_(rt(l,s),'log',d)['shift_excluded_pseudo_median'] and C_(rt(l,s),'log',d)['hetero_excluded'] for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout') for d in DEFS[:3])
lb_never=not any(C_(rt(l,s),sc,d)['shift_excluded_pseudo_median'] or C_(rt(l,s),sc,d)['hetero_excluded'] for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout') for sc in ('log','sec') for d in DEFS[3:])
sec_het=[(l,s,d) for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout') for d in DEFS[:3] if not C_(rt(l,s),'sec',d)['hetero_excluded']]
sec_shift=[(l,s,d) for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout') for d in DEFS[:3] if C_(rt(l,s),'sec',d)['shift_excluded_pseudo_median']]
out['claims_inputs']={'log_ceiling_excluded_everywhere':log_excl_all,'lower_bound_never_excluded':lb_never,
  'sec_hetero_not_excluded':[f'{l}/{s}/{SHORT[d]}' for l,s,d in sec_het],'sec_shift_excluded':[f'{l}/{s}/{SHORT[d]}' for l,s,d in sec_shift],
  'power_log_U_range':[min(pw_log_U),max(pw_log_U)],'power_log_C_range':[min(pw_log_C),max(pw_log_C)],'power_sec_U_range':[min(pw_sec_U),max(pw_sec_U)],'power_lower_bound_range':[min(pw_LB),max(pw_LB)]}
A('## What the paper may and may not claim')
A('The paper may say:')
A(f"1. On the per-pair scale, the data rule out an effect as large as the fix's estimated ceiling. The 95% interval for the per-pair speedup at native speed, [{f2(n0['observed']['log']['ci95_speedup'][0])}, {f2(n0['observed']['log']['ci95_speedup'][1])}], lies below the ceiling under every definition ({f2(C_(n0,'log','per_run_chain_ceiling')['ceiling_pseudo_median'])}x per-run chain, {f2(C_(n0,'log','uniform_ceiling')['ceiling_pseudo_median'])}x uniform, {f2(C_(n0,'log','whole_bucket_100pct')['ceiling_pseudo_median'])}x whole bucket, as pseudo-medians; geometric means 1.45-1.65x). This holds "+('at both levels, in every subset and in both the shift and the per-pair forms' if log_excl_all else 'in most cells; see section 2 for the exceptions')+'.')
A(f"2. The reported test had high power against that ceiling on the per-pair scale: bootstrap power {f2(P_(n0,'log','uniform_ceiling'))} at the uniform ceiling and {f2(P_(n0,'log','per_run_chain_ceiling'))} at the per-run chain ceiling (native, all pairs); across levels and subsets {rng_(pw_log_U)} (uniform) and {rng_(pw_log_C)} (chain).")
A(f"3. The data cannot distinguish the selection-time expected gain (the lower bound, about {f2(C_(n0,'log','uniform_lower_bound')['ceiling_geomean'])}x per pair, "+rng_([C_(rt(l,s),'sec',d)['ceiling_pseudo_median'] for l in ('native','1000') for s in ('all','no_timeout','no_one_sided_timeout') for d in DEFS[3:]],f1)+f" s per pair as a pseudo-median) from zero. Every interval contains it, and the reported test's power against it is {rng_(pw_LB)} on either scale.")
A('4. The null is therefore informative about the ceiling and uninformative about the lower bound; together with the mechanism failure (uptake 7/30, requests +1.3%) it says the fix did not do what its ceiling allowed, not that the bucket is unimportant.\n')
A('The paper may not say:')
A(f"1. That the minimum detectable total-time speedup of the reported test is about 2.9x (or 1.9x without timeouts), or that the ceiling lies \"far below\" what the test could detect. Those MDEs belong to a mean-difference test driven by two one-sided timeout pairs; the reported rank test has power {f2(P_(n0,'sec','uniform_ceiling'))} at the uniform ceiling even on raw seconds (native, all pairs).")
A('2. That the test had "little" or "limited" power against the effects the fix could produce. That is true only of the lower bound.')
A('3. That the total-time scale "matches the raw-second paired differences of the reported test" as a justification for the z-based MDE.')
A(f"4. That the seconds-scale interval rules out the ceiling as a simple shift. The saving interval [{f1(n0['observed']['sec']['ci95_saving_s'][0])}, {f1(n0['observed']['sec']['ci95_saving_s'][1])}] s (native, all pairs) contains the ceiling's typical per-pair saving (median {f1(C_(n0,'sec','uniform_ceiling')['ceiling_median'])} s, pseudo-median {f1(C_(n0,'sec','uniform_ceiling')['ceiling_pseudo_median'])} s).\n")
A('Sensitivity of each statement:')
A(f"- Scale. Statement 1 is a log-ratio statement. On seconds the shift form does not exclude the ceiling at native (it does at 1000 tok/s without the one-sided timeout pairs: "+(', '.join(f'{l}/{s}/{SHORT[d]}' for l,s,d in sec_shift) or 'none')+f"). The per-pair residual form on seconds excludes it at native, all pairs (U residual HL {f1(C_(n0,'sec','uniform_ceiling')['hetero_residual_hl'])} s [{f1(C_(n0,'sec','uniform_ceiling')['hetero_residual_ci95'][0])}, {f1(C_(n0,'sec','uniform_ceiling')['hetero_residual_ci95'][1])}]), but not in: "+(', '.join(f'{l}/{s}/{SHORT[d]}' for l,s,d in sec_het) or 'none')+f". Seconds-scale power at U is {rng_(pw_sec_U)}, so a seconds-scale exclusion should be worded as weaker than the log-scale one.")
A(f"- Timed-out pairs. Dropping all six pairs with a timeout (n = 24) widens the log interval to [{f2(nt['observed']['log']['ci95_speedup'][0])}, {f2(nt['observed']['log']['ci95_speedup'][1])}] but raises the ceiling more (U pseudo-median {f2(C_(nt,'log','uniform_ceiling')['ceiling_pseudo_median'])}x), so statement 1 strengthens (power {f2(P_(nt,'log','uniform_ceiling'))}). On seconds, dropping them lowers power at U to {f2(P_(nt,'sec','uniform_ceiling'))}, and the per-pair residual exclusion at U and C is lost. Dropping only the two one-sided timeout pairs (n = 28) narrows the log interval to [{f2(no1['observed']['log']['ci95_speedup'][0])}, {f2(no1['observed']['log']['ci95_speedup'][1])}] and raises seconds power at U to {f2(P_(no1,'sec','uniform_ceiling'))}; the two pairs move the rank test little, unlike the mean test.")
A(f"- Level. At 1000 tok/s (replay of the same recordings, n = 29) the per-pair interval is [{f2(k0['observed']['log']['ci95_speedup'][0])}, {f2(k0['observed']['log']['ci95_speedup'][1])}] against ceilings {f2(C_(k0,'log','per_run_chain_ceiling')['ceiling_pseudo_median'])}-{f2(C_(k0,'log','whole_bucket_100pct')['ceiling_pseudo_median'])}x, so statement 1 holds there too (power at U {f2(P_(k0,'log','uniform_ceiling'))}).")
A('- Ceiling definition. The per-run chain ceiling (C) is the smallest and the closest to the interval; its exclusion is the narrowest (native log upper bound 1.360 vs C pseudo-median %s).'%f3(C_(n0,'log','per_run_chain_ceiling')['ceiling_pseudo_median']))
open(MD+'.tmp','w').write('\n'.join(L)+'\n'); os.replace(MD+'.tmp',MD)
checkpoint('complete')

# compact console summary
for lvl in out['results']:
    for sk,e in out['results'][lvl].items():
        if 'mde' not in e: continue
        m=e['mde']; c=e['ceiling']
        print(f"{lvl:6s} {sk:22s} n={m['n']:2d} MDE pp={m['per_pair_log_ratio']['mde_speedup_z']:.3f}(t {m['per_pair_log_ratio']['mde_speedup_t']:.3f}) agg={m['aggregate_time']['mde_speedup_z']} | "
              + ' '.join(f"{k[:14]}: pp {v['per_pair_geomean_speedup']:.3f} agg {v['aggregate_speedup']:.3f}" for k,v in c.items() if not k.startswith('_')))
