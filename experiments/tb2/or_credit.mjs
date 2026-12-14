// OpenRouter credit check (GET /api/v1/key AND GET /api/v1/credits). Usage: node or_credit.mjs [abs_out_json]
// Prints {ts_utc,status,limit,limit_remaining,account_remaining,usage,usage_daily,is_free_tier} (label/ids stripped).
// Key read from the git-ignored .env at run time; never printed or written. Exit 0 if the call succeeded, 3 otherwise.
import fs from 'node:fs';
const ROOT='/Users/tung491/orca/projects/fast_harness';
const line=fs.readFileSync(ROOT+'/.env','utf8').split('\n').find(l=>l.startsWith('OPENROUTER_API_KEY='));
const K=line?line.slice('OPENROUTER_API_KEY='.length).trim().replace(/^["']|["']$/g,''):'';
let o={ts_utc:new Date().toISOString(),status:null};
try{
  const r=await fetch('https://openrouter.ai/api/v1/key',{headers:{authorization:'Bearer '+K}});o.status=r.status;
  const b=await r.json().catch(()=>null);const d=(b&&b.data)||{};
  const cr=await fetch('https://openrouter.ai/api/v1/credits',{headers:{authorization:'Bearer '+K}}).catch(()=>null);
  const cb=cr&&cr.ok?await cr.json().catch(()=>null):null;const cd=(cb&&cb.data)||{};
  const acctRem=(typeof cd.total_credits==='number'&&typeof cd.total_usage==='number')?+(cd.total_credits-cd.total_usage).toFixed(6):null;
  const keyRem=d.limit_remaining??null;
  const effRem=(acctRem!==null&&keyRem!==null)?Math.min(acctRem,keyRem):(acctRem??keyRem);
  Object.assign(o,{limit:d.limit??null,limit_remaining:effRem,key_limit_remaining:keyRem,account_remaining:acctRem,usage:d.usage??null,usage_daily:d.usage_daily??null,is_free_tier:d.is_free_tier??null});
}
catch(e){o.error=String(e.message||e);}
let s=JSON.stringify(o); if(K) s=s.split(K).join('[REDACTED]');
if(process.argv[2]) fs.appendFileSync(process.argv[2],s+'\n');
console.log(s); process.exit(o.status===200?0:3);