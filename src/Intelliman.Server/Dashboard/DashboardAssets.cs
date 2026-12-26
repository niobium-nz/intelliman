namespace Intelliman.Server.Dashboard;

internal static class DashboardAssets
{
    internal const string Html = """
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Intelliman private status</title><link rel="stylesheet" href="/operator/dashboard/style.css"><script defer src="/operator/dashboard/app.js"></script></head>
<body><main><header><p id="scope" class="eyebrow">PRIVATE · OWNED SCOPE</p><h1>Relay status</h1><p>Read-only status from durable storage. Provider acceptance is not a phone delivery receipt. Recovery controls use the existing private operator APIs.</p></header>
<section><label for="key">Existing operator key</label><input id="key" type="password" autocomplete="off" spellcheck="false">
<button id="connect">Load routes</button><p id="notice" role="status"></p></section>
<section><div class="filters"><label>Source / route<select id="route" disabled></select></label><label>Job ID (optional)<input id="job" maxlength="64"></label><label>Target key (optional)<input id="target" maxlength="64"></label><button id="refresh" disabled>Refresh status</button></div></section>
<section><h2>Source and workload</h2><div id="summary" class="cards"></div></section><section><h2>Jobs and targets</h2><p id="listing"></p><div id="jobs"></div></section>
<section><h2>Operator recovery</h2><p>All changes require explicit confirmation and the server's existing operator authorization. Pausing admission does not stop an in-flight operation or the sender session.</p>
<label for="reason">Reason recorded with the action</label><input id="reason" maxlength="256" autocomplete="off">
<button id="admission">Read admission status</button><p id="gate" role="status"></p>
<button id="pause" disabled>Pause new sends</button> <button id="resume" disabled>Resume admission</button>
<h3>Existing job or a deliberate replay</h3><p>Select a target from the current status results. Same-job resume keeps the original retry limits; a deliberate replay may send duplicate content.</p>
<label for="action-target">Target from current results</label><select id="action-target" disabled></select>
<button id="resume-job" disabled>Resume selected job</button>
<label for="replay-id">Replay receipt ID</label><input id="replay-id" maxlength="36" autocomplete="off" spellcheck="false">
<button id="new-replay">New replay ID</button> <button id="replay-preview" disabled>Preview replay</button> <button id="replay-admit" disabled>Record replay intent</button>
<button id="replay-status">Read replay status</button> <button id="replay-execute" disabled>Execute next bounded replay step</button>
<p id="replay-result" role="status"></p><p id="action-result" role="status"></p>
<h3>Separate operator profiles</h3><p>For the account's session controls use its private onboarding surface <code>/operator/whatsapp/onboarding</code>. Reader and Sender have different owning profiles; this page does not start, link or stop a WhatsApp account.</p>
<dl><dt>Dead-letter inspection (dedicated operator host)</dt><dd>POST /operator/dead-letter/inspect, /preview, /admit, /status</dd><dt>Explicit repair (owning gated Dispatcher, if enabled)</dt><dd>POST /operator/dead-letter/execute</dd></dl>
<p>These separate routes are not necessarily available in this profile. No action is retried automatically. Record the receipt ID and refresh existing evidence after a missing response.</p></section></main></body></html>
""";
    internal const string Css = """
:root{font-family:system-ui,sans-serif;color:#19283a;background:#f5f7fb;font-size:16px}body{margin:0}main{max-width:1100px;margin:auto;padding:24px}header{margin:12px 0 24px}.eyebrow{font-size:.75rem;letter-spacing:.12em;color:#4e6384;font-weight:700}h1{font-size:2rem;margin:.25rem 0}h2{font-size:1.15rem}section{background:white;border:1px solid #dfe5ed;padding:18px;border-radius:12px;margin:14px 0}p{line-height:1.5}label{display:block;font-weight:600}input,select,button{font:inherit;padding:9px;border:1px solid #9caac0;border-radius:6px;max-width:100%;box-sizing:border-box}input,select{display:block;width:100%;margin-top:5px}button{background:#174a8a;color:white;cursor:pointer;margin-top:10px}button:disabled{opacity:.5;cursor:default}.filters,.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}.cards>div{background:#f2f5fa;padding:12px;border-radius:8px}.job{border-top:1px solid #dfe5ed;padding:12px 0;overflow-wrap:anywhere}.target{padding:7px 0 7px 16px;border-left:3px solid #b7c8da;overflow-wrap:anywhere}#action-result,#replay-result{overflow-wrap:anywhere}h3{font-size:1rem;margin-top:22px}dt{font-weight:600}dd{margin:0 0 10px;font-family:monospace;overflow-wrap:anywhere}#notice{min-height:1rem;color:#843614}
""";
    internal const string Js = """
'use strict';
const $=id=>document.getElementById(id), route=$('route'), target=$('action-target');
let catalog=[],choices=[],gate=null,preview=null,replayReady=false,busy=false;
const recovery='/operator/recovery/', replay=recovery+'replay/';
const buttons=['connect','refresh','admission','pause','resume','resume-job','new-replay','replay-preview','replay-admit','replay-status','replay-execute'];
const inputs=['key','job','target','reason','replay-id'];
const hex=v=>typeof v==='string'&&v.length===64&&!/[^0-9a-f]/.test(v), uuid=v=>/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v);
const text=(p,t)=>{const e=document.createElement('div');e.textContent=t;p.append(e);return e};
const choice=()=>choices[Number(target.value)]||null;
const reason=()=>$('reason').value.trim(), id=()=>$('replay-id').value.trim().toLowerCase();
function sync(){
  const selected=choice(), signed=$('key').value.length>0, why=reason().length>0, replayId=uuid(id());
  for(const b of buttons) $(b).disabled=busy||!signed;
  for(const i of inputs) $(i).disabled=busy;
  route.disabled=busy||catalog.length===0;
  target.disabled=busy||choices.length===0;
  for(const [b,enabled] of Object.entries({'refresh':catalog.length>0,'admission':catalog.length>0,'pause':catalog.length>0&&gate?.paused===false&&why,'resume':catalog.length>0&&gate?.paused===true&&why,
    'resume-job':!!selected&&why,'replay-preview':!!selected&&why&&replayId,'replay-admit':!!preview,
    'replay-status':catalog.length>0&&replayId,'replay-execute':replayReady&&!!selected&&replayId})) $(b).disabled=busy||!signed||!enabled;
}
function invalidateReplay(){preview=null;replayReady=false;}
function clearChoices(){choices=[];target.replaceChildren();invalidateReplay();}
function clear(){ $('summary').replaceChildren();$('jobs').replaceChildren();$('listing').textContent='';clearChoices(); }
function clearCatalog(){catalog=[];route.replaceChildren();$('scope').textContent='PRIVATE · OWNED SCOPE';}
function clearGate(){gate=null;$('gate').textContent='';}
function clearScope(){clearCatalog();clearGate();clear();}
const obj=v=>v!==null&&typeof v==='object'&&!Array.isArray(v);
const alias=v=>typeof v==='string'&&v.length>=1&&v.length<=128&&!/[^A-Za-z0-9_.-]/.test(v);
function sourceKind(key){
  if(typeof key!=='string'||!alias(key.slice(2)))return null;
  return key.startsWith('1-')?'WhatsApp':key.startsWith('2-')?'FacebookPage':null;
}
function ownedCatalog(rows){
  if(!Array.isArray(rows)||rows.some(c=>!obj(c)||!['TEST','PROD'].includes(c.environment)
    ||sourceKind(c.sourceKey)===null||c.sourceKind!==sourceKind(c.sourceKey)||!alias(c.routeId)
    ||c.environment!==rows[0].environment))throw Error();
  if(new Set(rows.map(c=>JSON.stringify([c.sourceKey,c.routeId]))).size!==rows.length)throw Error();
  return rows;
}
const count=v=>Number.isSafeInteger(v)&&v>=0;
const timeOrNull=v=>v===null||(typeof v==='string'&&Number.isFinite(Date.parse(v)));
const jobStates=['Unavailable','Pending','InFlight','Uncertain','ProviderAccepted','ActionRequired'];
const hostStates=['Unavailable','Stopped','Starting','Running'];
const sessionStates=['Unavailable','Stopped','Starting','Working','AuthenticationNeeded'];
function validJob(j){
  if(!obj(j)||!hex(j.jobId)||!['Dispatch','Preprocess'].includes(j.stage)||!timeOrNull(j.capturedAt)
    ||!obj(j.status)||!jobStates.includes(j.status.state)||!count(j.status.totalTargets)
    ||!count(j.status.completedTargets)||j.status.totalTargets>32||j.status.completedTargets>j.status.totalTargets
    ||!Array.isArray(j.targets)||j.targets.length>j.status.totalTargets)return false;
  if(j.stage==='Preprocess'&&(j.status.totalTargets!==0||j.targets.length!==0))return false;
  if(j.targets.some(t=>!obj(t)||!hex(t.targetKey)||!alias(t.groupAlias)||!jobStates.includes(t.state)
    ||!count(t.operationCount)||t.operationCount<1||t.operationCount>16
    ||(t.acceptedOperations!==null&&(!count(t.acceptedOperations)||t.acceptedOperations>t.operationCount))))return false;
  return new Set(j.targets.map(t=>t.targetKey)).size===j.targets.length;
}
function validStatus(v,c,q){
  if((q.jobId!==null&&!hex(q.jobId))||(q.targetKey!==null&&(q.jobId===null||!hex(q.targetKey))))return false;
  return obj(v)&&v.environment===c.environment&&v.sourceKey===c.sourceKey&&v.routeId===c.routeId&&v.sourceKind===c.sourceKind
    &&obj(v.source)&&typeof v.source.available==='boolean'&&timeOrNull(v.source.lastObservedAt)&&timeOrNull(v.source.lastPagePollCompletedAt)
    &&typeof v.sourceObservationListingComplete==='boolean'&&typeof v.jobListingComplete==='boolean'
    &&hostStates.includes(v.cloudDispatcher)&&hostStates.includes(v.edgeRoleSource)&&sessionStates.includes(v.sender)
    &&(c.sourceKind==='WhatsApp'?sessionStates.includes(v.reader):v.reader===null)
    &&Array.isArray(v.jobs)&&v.jobs.length<=50&&v.jobs.every(j=>validJob(j)
      &&(q.jobId===null||j.jobId===q.jobId)
      &&(q.targetKey===null||(j.stage==='Dispatch'&&j.targets.length===1&&j.targets[0].targetKey===q.targetKey)))
    &&new Set(v.jobs.map(j=>j.jobId)).size===v.jobs.length;
}
function state(v){return v==null?'Not applicable':v;}
async function call(path,body,purpose='dashboard'){
  const headers={Authorization:'Bearer '+$('key').value};
  if(body!==undefined){headers['Content-Type']='application/json';headers['X-Intelliman-Operation']=purpose;}
  const r=await fetch(path,{method:body===undefined?'GET':'POST',headers,body:body===undefined?undefined:JSON.stringify(body),
    cache:'no-store',credentials:'omit',redirect:'error',mode:'same-origin'});
  if(!r.ok)throw Error('Unavailable ('+r.status+')');return r.json();
}
function bind(button,fn,error='notice'){
  $(button).addEventListener('click',async()=>{if(busy||$(button).disabled)return;busy=true;sync();
    try{await fn();}catch(e){$(error).textContent=(e instanceof Error&&/^Unavailable \([0-9]{3}\)$/.test(e.message))?e.message:'Unavailable. Read current status before another attempt.';}
    finally{busy=false;sync();}
  });
}
$('key').addEventListener('input',()=>{clearCatalog();clear();gate=null;$('gate').textContent='';$('replay-result').textContent='';$('action-result').textContent='';sync();});
for(const field of ['reason','replay-id','action-target']) $(field).addEventListener(field==='action-target'?'change':'input',()=>{invalidateReplay();sync();});
for(const field of ['route','job','target']) $(field).addEventListener(field==='route'?'change':'input',()=>{clear();sync();});
bind('connect',async()=>{clear();clearCatalog();gate=null;$('gate').textContent='';
  catalog=ownedCatalog(await call('/operator/dashboard/api/catalog'));
  if(catalog.length)$('scope').textContent='PRIVATE · '+catalog[0].environment;
  for(let i=0;i<catalog.length;i++){const e=document.createElement('option');e.value=i;e.textContent=catalog[i].sourceKey+' / '+catalog[i].routeId;route.append(e);}
  $('notice').textContent='';
});
bind('refresh',async()=>{clear();const c=catalog[Number(route.value)];if(!c)return;
  const q={environment:c.environment,sourceKey:c.sourceKey,routeId:c.routeId,jobId:$('job').value.trim()||null,targetKey:$('target').value.trim()||null};
  let v;
  try{v=await call('/operator/dashboard/api/status',q);}
  catch(e){
    if(e instanceof Error&&/^Unavailable \([0-9]{3}\)$/.test(e.message))clearGate();else clearScope();
    throw e;
  }
  if(!validStatus(v,c,q)){clearScope();throw Error();}
  $('notice').textContent='';
  for(const [k,value] of Object.entries({'Source storage':v.source.available?'Verified read':'Unavailable','Latest observed post':v.sourceObservationListingComplete?(v.source.lastObservedAt||'No observation'):'Unavailable (bounded scan incomplete)','Page checkpoint':v.sourceKind==='FacebookPage'?(v.source.lastPagePollCompletedAt||'Unavailable'):'Not applicable','Cloud Dispatcher host':state(v.cloudDispatcher),'Source workload host':state(v.edgeRoleSource),'Sender session':state(v.sender),'Reader session':state(v.reader)}))text($('summary'),k+': '+value);
  $('listing').textContent=v.jobListingComplete?'Bounded query complete.':'Partial or unavailable listing; not evidence of absence.';
  for(const j of v.jobs){const el=text($('jobs'),j.jobId+' · '+(j.capturedAt||'Unknown time')+' · '+j.status.state+' · '+(j.stage==='Preprocess'?'Preprocessing input; no delivery evidence':j.status.completedTargets+'/'+j.status.totalTargets+' targets accepted'));el.className='job';
    for(const t of j.targets){const d=text(el,t.groupAlias+' · '+t.state+' · '+(t.acceptedOperations==null?'Unknown':t.acceptedOperations)+'/'+t.operationCount+' operations · '+t.targetKey);d.className='target';
      if(j.stage==='Dispatch'&&hex(j.jobId)&&hex(t.targetKey)&&t.state!=='Unavailable'){
        const v={sourceKey:c.sourceKey,jobId:j.jobId,targetKey:t.targetKey,label:c.sourceKey+' / '+c.routeId+' / '+t.groupAlias+' / '+j.jobId+' / '+t.targetKey};
        const e=document.createElement('option');e.value=choices.length;e.textContent=v.label;target.append(e);choices.push(v);
      }
    }
  }
});
bind('admission',async()=>{gate=null;const v=await call(recovery+'admission');if(typeof v.paused!=='boolean'||!Number.isSafeInteger(v.version))throw Error();
  gate=v;$('gate').textContent='Admission '+(v.paused?'paused':'open')+' (version '+v.version+'). Existing in-flight work may continue.';
},'gate');
function mutationError(element,actionId){$(element).textContent='Outcome unconfirmed. Receipt '+actionId+'. Read current status before another attempt.';}
for(const operation of ['pause','resume']) bind(operation,async()=>{
  if(!gate||gate.paused===(operation==='pause')||!reason())return;
  if(!confirm((operation==='pause'?'Pause':'Resume')+' new sends for the owning '+catalog[0].environment+' sender? Reason: '+reason()))return;
  const actionId=crypto.randomUUID();gate=null;invalidateReplay();$('gate').textContent='Read admission status again.';
  mutationError('action-result',actionId);
  try{const v=await call(recovery+'admission/'+operation,{actionId,reason:reason()},operation);
    if(v.applied===true&&Number.isSafeInteger(v.gateVersion))$('action-result').textContent='Admission action recorded at gate version '+v.gateVersion+'. Receipt '+actionId+'.';
  }catch{return;}
},'action-result');
function requested(){const v=choice();return v&&reason()?{reason:reason(),sourceKey:v.sourceKey,jobId:v.jobId,targetKey:v.targetKey}:null;}
bind('resume-job',async()=>{const request=requested();if(!request||!confirm('Resume this original job using ordinary retry limits? '+choice().label+'\nReason: '+reason()))return;
  const actionId=crypto.randomUUID();invalidateReplay();mutationError('action-result',actionId);
  try{const v=await call(recovery+'resume-job',{...request,actionId,confirm:true},'recovery');
    const outcome=['Provider accepted (not phone delivery)','Retryable','In flight','Uncertain','Action required'][v.outcome];
    if(v.targetKey===request.targetKey&&outcome&&Number.isSafeInteger(v.acceptedOperations))
      $('action-result').textContent='Receipt '+actionId+': '+outcome+'; accepted operations '+v.acceptedOperations+'.';
  }catch{return;}finally{clearChoices();}
},'action-result');
bind('new-replay',async()=>{$('replay-id').value=crypto.randomUUID();invalidateReplay();$('replay-result').textContent='New ID only. No replay exists until an intent is recorded.';},'replay-result');
bind('replay-preview',async()=>{invalidateReplay();const request=requested(),replayId=id();if(!request||!uuid(replayId))return;
  const v=await call(replay+'preview',{...request,replayId},'recovery');
  if(v.replayId!==replayId||v.originalJobId!==request.jobId||v.targetKey!==request.targetKey||!hex(v.evidenceSha256)||!Number.isSafeInteger(v.operationCount)||v.operationCount<1)throw Error();
  preview={...request,replayId,expectedEvidenceSha256:v.evidenceSha256};
  $('replay-result').textContent='Preview only: '+v.operationCount+' original operations. Receipt '+replayId+'. Recording an intent is not execution.';
},'replay-result');
function showReplay(v,replayId){
  if(!obj(v)||v.replayId!==replayId)throw Error();
  const phase=['Ready','Claimed','Complete','Uncertain','ActionRequired','AwaitingCustody'][v.state],selected=choice();
  if(phase==='AwaitingCustody'){
    if(v.custodyRecorded!==false||v.ambiguous!==false||v.originalJobId!==null||v.targetKey!==null
      ||v.acceptedOperations!==null||v.totalOperations!==null||v.claimExpiresAt!==null)throw Error();
    $('replay-result').textContent='Replay '+replayId+': AwaitingCustody; execution is unavailable until exact original ownership is recorded.';
    return false;
  }
  if(!phase||!hex(v.originalJobId)||!hex(v.targetKey))throw Error();
  $('replay-result').textContent='Replay '+replayId+': '+phase+'; '+state(v.acceptedOperations)+' / '+state(v.totalOperations)+' provider-accepted operations (not phone delivery). Job '+v.originalJobId+' / target '+v.targetKey+'.';
  return v.custodyRecorded===true&&v.ambiguous===false&&phase==='Ready'&&!!selected&&selected.jobId===v.originalJobId&&selected.targetKey===v.targetKey;
}
bind('replay-admit',async()=>{if(!preview||!choice()||!confirm('Record a deliberate replay intent for '+choice().label+'? This can duplicate content when later executed. Reason: '+reason()))return;
  const request=preview;invalidateReplay();mutationError('replay-result',request.replayId);
  try{showReplay(await call(replay+'admit',{...request,confirm:true},'recovery'),request.replayId);}catch{return;}
},'replay-result');
bind('replay-status',async()=>{invalidateReplay();const replayId=id();if(!uuid(replayId))return;
  replayReady=showReplay(await call(replay+'status',{replayId},'recovery'),replayId);
},'replay-result');
bind('replay-execute',async()=>{const replayId=id();if(!replayReady||!choice()||!confirm('Execute the next bounded step of deliberate replay '+replayId+' for '+choice().label+'? This may send duplicate content.'))return;
  invalidateReplay();mutationError('replay-result',replayId);
  try{showReplay(await call(replay+'execute',{replayId,confirm:true},'recovery'),replayId);}catch{return;}
},'replay-result');
sync();
""";
}
