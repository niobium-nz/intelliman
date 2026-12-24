namespace Intelliman.Server.Dashboard;

internal static class DashboardAssets
{
    internal const string Html = """
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Intelliman private status</title><link rel="stylesheet" href="/operator/dashboard/style.css"><script defer src="/operator/dashboard/app.js"></script></head>
<body><main><header><p class="eyebrow">PRIVATE · TEST</p><h1>Relay status</h1><p>Read-only evidence from durable storage. Provider acceptance is not a phone delivery receipt.</p></header>
<section><label for="key">Existing operator key</label><input id="key" type="password" autocomplete="off" spellcheck="false">
<button id="connect">Load routes</button><p id="notice" role="status"></p></section>
<section><div class="filters"><label>Source / route<select id="route" disabled></select></label><label>Job ID (optional)<input id="job" maxlength="64"></label><label>Target key (optional)<input id="target" maxlength="64"></label><button id="refresh" disabled>Refresh status</button></div></section>
<section><h2>Source and workload</h2><div id="summary" class="cards"></div></section><section><h2>Jobs and targets</h2><p id="listing"></p><div id="jobs"></div></section>
<section><h2>Operator recovery</h2><p>Recovery actions are authorized separately. This dashboard cannot resume, pause, replay or execute repair.</p>
<button id="admission">Read admission status</button><p id="gate" role="status"></p>
<dl><dt>Admission status</dt><dd>GET /operator/recovery/admission</dd><dt>Pause / resume</dt><dd>POST /operator/recovery/admission/pause or /resume</dd><dt>Dead-letter inspection (dedicated operator host)</dt><dd>POST /operator/dead-letter/inspect, /preview, /admit, /status</dd><dt>Explicit repair (owning gated Dispatcher, if enabled)</dt><dd>POST /operator/dead-letter/execute</dd></dl>
<p>Use the existing private operator endpoints and explicit confirmation. The routes above may be on separate profiles; availability is not implied.</p></section></main></body></html>
""";
    internal const string Css = """
:root{font-family:system-ui,sans-serif;color:#19283a;background:#f5f7fb;font-size:16px}body{margin:0}main{max-width:1100px;margin:auto;padding:24px}header{margin:12px 0 24px}.eyebrow{font-size:.75rem;letter-spacing:.12em;color:#4e6384;font-weight:700}h1{font-size:2rem;margin:.25rem 0}h2{font-size:1.15rem}section{background:white;border:1px solid #dfe5ed;padding:18px;border-radius:12px;margin:14px 0}p{line-height:1.5}label{display:block;font-weight:600}input,select,button{font:inherit;padding:9px;border:1px solid #9caac0;border-radius:6px;max-width:100%;box-sizing:border-box}input,select{display:block;width:100%;margin-top:5px}button{background:#174a8a;color:white;cursor:pointer;margin-top:10px}button:disabled{opacity:.5;cursor:default}.filters,.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}.cards>div{background:#f2f5fa;padding:12px;border-radius:8px}.job{border-top:1px solid #dfe5ed;padding:12px 0;overflow-wrap:anywhere}.target{padding:7px 0 7px 16px;border-left:3px solid #b7c8da;overflow-wrap:anywhere}dt{font-weight:600}dd{margin:0 0 10px;font-family:monospace;overflow-wrap:anywhere}#notice{min-height:1rem;color:#843614}
""";
    internal const string Js = """
'use strict';
const $=id=>document.getElementById(id), route=$('route'); let catalog=[];
const text=(p,t)=>{const e=document.createElement('div');e.textContent=t;p.append(e);return e};
async function call(path,body){const headers={Authorization:'Bearer '+$('key').value,'X-Intelliman-Operation':'dashboard'};
if(body!==undefined)headers['Content-Type']='application/json';
const r=await fetch(path,{method:body===undefined?'GET':'POST',headers,body:body===undefined?undefined:JSON.stringify(body),cache:'no-store'});
if(!r.ok)throw Error('Unavailable ('+r.status+')');return r.json();}
function clear(){ $('summary').replaceChildren();$('jobs').replaceChildren();$('listing').textContent=''; }
function state(v){return v==null?'Not applicable':v;}
$('connect').addEventListener('click',async()=>{clear();route.replaceChildren();route.disabled=true;$('refresh').disabled=true;try{
catalog=await call('/operator/dashboard/api/catalog');for(let i=0;i<catalog.length;i++){const e=document.createElement('option');e.value=i;e.textContent=catalog[i].sourceKey+' / '+catalog[i].routeId;route.append(e);}
route.disabled=catalog.length===0;$('refresh').disabled=route.disabled;$('notice').textContent='';}catch(e){$('notice').textContent=e.message;}});
$('refresh').addEventListener('click',async()=>{clear();try{const c=catalog[Number(route.value)],q={environment:c.environment,sourceKey:c.sourceKey,routeId:c.routeId,jobId:$('job').value.trim()||null,targetKey:$('target').value.trim()||null};
const v=await call('/operator/dashboard/api/status',q);$('notice').textContent='';
for(const [k,value] of Object.entries({'Source storage':v.source.available?'Verified read':'Unavailable','Latest observed post':v.sourceObservationListingComplete?(v.source.lastObservedAt||'No observation'):'Unavailable (bounded scan incomplete)','Page checkpoint':v.sourceKind==='FacebookPage'?(v.source.lastPagePollCompletedAt||'Unavailable'):'Not applicable','Cloud Dispatcher host':state(v.cloudDispatcher),'Source workload host':state(v.edgeRoleSource),'Sender session':state(v.sender),'Reader session':state(v.reader)}))text($('summary'),k+': '+value);
$('listing').textContent=v.jobListingComplete?'Bounded query complete.':'Partial or unavailable listing; not evidence of absence.';
for(const j of v.jobs){const el=text($('jobs'),j.jobId+' · '+(j.capturedAt||'Unknown time')+' · '+j.status.state+' · '+(j.stage==='Preprocess'?'Preprocessing input; no delivery evidence':j.status.completedTargets+'/'+j.status.totalTargets+' targets accepted'));el.className='job';
for(const t of j.targets){let label=t.groupAlias+' · '+t.state+' · '+(t.acceptedOperations==null?'Unknown':t.acceptedOperations)+'/'+t.operationCount+' operations · '+t.targetKey;const d=text(el,label);d.className='target';}}
}catch(e){$('notice').textContent=e.message;}});
$('admission').addEventListener('click',async()=>{try{const v=await call('/operator/recovery/admission');$('gate').textContent='Admission '+(v.paused?'paused':'open')+' (version '+v.version+'). Existing in-flight work may continue.';}catch(e){$('gate').textContent=e.message;}});
""";
}
