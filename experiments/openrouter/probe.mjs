// OpenRouter (pinned to Cerebras) vs direct Cerebras probe. Node stdlib only.
// Usage: node probe.mjs <abs_out_dir>. Keys read from the git-ignored .env at run time; never logged or written.
import fs from 'node:fs';
const ROOT='/Users/tung491/orca/projects/fast_harness';
const OUT=process.argv[2]; fs.mkdirSync(OUT,{recursive:true});
const env=Object.fromEntries(fs.readFileSync(ROOT+'/.env','utf8').split('\n').map(l=>l.match(/^([A-Z_]+)=(.*)$/)).filter(Boolean).map(m=>[m[1],m[2].trim().replace(/^["']|["']$/g,'')]));
const ORK=env.OPENROUTER_API_KEY, CBK=env.CEREBRAS_API_KEY;
const SECRETS=[ORK,CBK].filter(Boolean);
const scrub=s=>{s=String(s);for(const k of SECRETS)s=s.split(k).join('<REDACTED>');return s;};
const jl=OUT+'/requests.jsonl';
const save=o=>fs.appendFileSync(jl,scrub(JSON.stringify(o))+'\n');
const now=()=>performance.timeOrigin+performance.now();
const PIN={only:['cerebras/fp16'],allow_fallbacks:false};
const LAT_PROMPT=[{role:'user',content:'Write exactly five plain sentences about rivers. No lists, no headings.'}];
const TOOLS=[{type:'function',function:{name:'get_weather',description:'Get current weather for a city',parameters:{type:'object',properties:{city:{type:'string'}},required:['city']}}}];
function respHeaders(h){const o={};for(const [k,v] of h){if(k==='set-cookie')continue;o[k]=v;}return o;}
async function chat(route,label,extra){
  const or=route==='openrouter';
  const url=or?'https://openrouter.ai/api/v1/chat/completions':'https://api.cerebras.ai/v1/chat/completions';
  const body={model:or?'openai/gpt-oss-120b':'gpt-oss-120b',stream:true,stream_options:{include_usage:true},...extra};
  if(or){body.provider=PIN; if(body.reasoning_effort){body.reasoning={effort:body.reasoning_effort};delete body.reasoning_effort;}}
  const rec={route,label,ts:new Date().toISOString(),request_body:body};
  const t0=now(); let res;
  try{res=await fetch(url,{method:'POST',headers:{'content-type':'application/json',authorization:'Bearer '+(or?ORK:CBK)},body:JSON.stringify(body)});}
  catch(e){rec.error='fetch: '+e.message;save(rec);return rec;}
  rec.status=res.status; rec.headers_ms=now()-t0; rec.resp_headers=respHeaders(res.headers);
  if(!res.ok||!res.body){rec.error_body=(await res.text()).slice(0,2000);save(rec);return rec;}
  const dec=new TextDecoder(); let buf='', first=null, last=null, usage=null, providers=new Set(), ids=new Set(), content='', reasoning='', toolCalls={}, finish=null, nEv=0, errs=[];
  for await (const chunk of res.body){
    buf+=dec.decode(chunk,{stream:true}); let i;
    while((i=buf.indexOf('\n'))>=0){const line=buf.slice(0,i).trim(); buf=buf.slice(i+1);
      if(!line.startsWith('data:'))continue; const d=line.slice(5).trim(); if(d==='[DONE]')continue;
      let j; try{j=JSON.parse(d);}catch{continue;}
      if(j.error)errs.push(j.error); if(j.provider)providers.add(j.provider); if(j.id)ids.add(j.id); if(j.usage)usage=j.usage;
      const ch=j.choices&&j.choices[0]; if(!ch)continue; if(ch.finish_reason)finish=ch.finish_reason;
      const dl=ch.delta||{}; const r=dl.reasoning||dl.reasoning_content||'';
      const tok=(dl.content||'')+r+(dl.tool_calls?JSON.stringify(dl.tool_calls):'');
      if(dl.content)content+=dl.content; if(r)reasoning+=r;
      if(dl.tool_calls)for(const tc of dl.tool_calls){const k=tc.index??0;toolCalls[k]=toolCalls[k]||{name:'',arguments:''};if(tc.function?.name)toolCalls[k].name+=tc.function.name;if(tc.function?.arguments)toolCalls[k].arguments+=tc.function.arguments;}
      if(tok){const t=now(); if(first===null)first=t; last=t; nEv++;}
    }}
  const tEnd=now();
  Object.assign(rec,{ttft_ms:first!==null?first-t0:null,gen_ms:first!==null?last-first:null,total_ms:tEnd-t0,n_token_events:nEv,usage,
    tok_s:(usage&&first!==null&&last>first)?usage.completion_tokens/((last-first)/1000):null,
    providers:[...providers],gen_ids:[...ids],finish_reason:finish,content:content.slice(0,1500),reasoning_chars:reasoning.length,tool_calls:Object.values(toolCalls),stream_errors:errs});
  save(rec); return rec;
}
const out={};
// latency: interleave routes, 3 each, identical prompt
for(let k=1;k<=3;k++){
  for(const route of ['openrouter','direct']){
    await chat(route,'latency_'+k,{messages:LAT_PROMPT,max_tokens:300,reasoning_effort:'low',temperature:0});
  }
}
// OpenRouter capability checks
await chat('openrouter','tools',{messages:[{role:'user',content:'What is the weather in Paris right now? Use the tool.'}],tools:TOOLS,tool_choice:'auto',max_tokens:300,reasoning_effort:'low'});
await chat('openrouter','max_tokens_40960',{messages:[{role:'user',content:'Reply with the single word OK.'}],max_tokens:40960,reasoning_effort:'low'});
// account info + generation provider lookup (GET, no generation)
const kres=await fetch('https://openrouter.ai/api/v1/key',{headers:{authorization:'Bearer '+ORK}});
const key={status:kres.status,body:await kres.json().catch(()=>null)};
if(key.body&&key.body.data){delete key.body.data.label;}
fs.writeFileSync(OUT+'/key_info.json',scrub(JSON.stringify(key,null,2)));
await new Promise(r=>setTimeout(r,4000));
const recs=fs.readFileSync(jl,'utf8').trim().split('\n').map(l=>JSON.parse(l)).filter(r=>r.route==='openrouter');
const gens=[];
for(const r of recs){for(const id of r.gen_ids||[]){const g=await fetch('https://openrouter.ai/api/v1/generation?id='+encodeURIComponent(id),{headers:{authorization:'Bearer '+ORK}});
  const b=await g.json().catch(()=>null); const d=b&&b.data||{};
  gens.push({label:r.label,id,status:g.status,provider_name:d.provider_name,model:d.model,latency:d.latency,generation_time:d.generation_time,native_tokens_completion:d.native_tokens_completion,total_cost:d.total_cost,error:b&&b.error});}}
fs.writeFileSync(OUT+'/generations.json',scrub(JSON.stringify(gens,null,2)));
console.log('done');
