using Intelliman.Contracts.Configuration;

namespace Intelliman.Server.Recovery;

// Private shell only; every data read and intent continues to use the exact
// configured dedicated private API authorization, scope, preview and durable receipt rules.
internal static class DeadLetterBrowserAssets
{
    internal const string Html = """
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Dead-letter review · Intelliman</title><link rel="stylesheet" href="/operator/dead-letter/style.css"><script defer src="/operator/dead-letter/app.js"></script></head>
<body><main><header><p id="custody" class="eyebrow">PRIVATE · __CUSTODY_LABEL__</p><h1>Dead-letter review</h1><p>Inspect existing work and record an exact repair intent. This console does not settle messages or execute delivery.</p></header>
<section><h2>Connect and inspect</h2><label for="key">Operator credential</label><input id="key" type="password" autocomplete="off" spellcheck="false" maxlength="256"><label>Page size<input id="count" type="number" min="1" max="5" value="5"></label><p>Inspect from the beginning or follow the next verified page. Provider positions are handled automatically.</p><button id="inspect">Inspect first page</button> <button id="next" disabled>Inspect next page</button><p id="listing" role="status"></p><label for="evidence">Verified evidence</label><select id="evidence" disabled></select></section>
<section><h2>Preview and record</h2><label for="action">Review action</label><select id="action"><option value="1">Inspect malformed evidence</option><option value="2">Record uncertain reconciliation</option><option value="3">Resume one exhausted target</option></select><label for="reason">Reason</label><textarea id="reason" maxlength="512" rows="3"></textarea><label for="target">Eligible target (after first preview)</label><select id="target" disabled></select><p id="preview-result" role="status"></p><button id="preview" disabled>Preview current evidence</button> <button id="admit" disabled>Record exact repair intent</button></section>
<section><h2>Receipt and status</h2><p>Record is not execution. If the response is uncertain, keep this tab and read the same receipt before another action.</p><p id="receipt" role="status"></p><button id="status" disabled>Read recorded status</button></section><p id="busy" role="status" aria-live="polite"></p><p id="error" role="alert"></p></main></body></html>
""";
    internal static string HtmlFor(DeploymentEnvironment environment)
    {
        if (environment is not (DeploymentEnvironment.Test or DeploymentEnvironment.Prod))
            throw new InvalidOperationException("Expected the validated hosted custody label.");
        return Html.Replace("__CUSTODY_LABEL__",environment.ToString().ToUpperInvariant(),StringComparison.Ordinal);
    }

    internal const string Css = """
:root{font:16px system-ui,sans-serif;color:#19283a;background:#f5f7fb}body{margin:0}main{max-width:900px;margin:auto;padding:24px}h1{font-size:2rem;margin:.4rem 0}h2{font-size:1.15rem}section{background:white;border:1px solid #dfe5ed;border-radius:12px;padding:18px;margin:14px 0}p{line-height:1.5;overflow-wrap:anywhere}.eyebrow{letter-spacing:.12em;font-weight:700;font-size:.75rem;color:#4e6384}label{display:block;font-weight:600;margin-top:12px}input,select,textarea,button{font:inherit;box-sizing:border-box;max-width:100%;padding:9px;border:1px solid #9caac0;border-radius:6px}input,select,textarea{display:block;width:100%;margin-top:5px}button{background:#174a8a;color:white;cursor:pointer;margin-top:10px}button:disabled{opacity:.5;cursor:default}.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}#error{color:#923318}#busy:not(:empty):before{content:"";display:inline-block;width:.85em;height:.85em;border:2px solid currentColor;border-right-color:transparent;border-radius:50%;margin-right:.6em;animation:spin .8s linear infinite}@keyframes spin{to{transform:rotate(360deg)}}@media(prefers-reduced-motion:reduce){#busy:before{animation:none}}
""";
    internal const string Js = """
'use strict';
const $=id=>document.getElementById(id), base='/operator/dead-letter/ui/';
const fields=['key','count','evidence','action','reason','target'];
const displayedCustody=$('custody').textContent;
const expectedEnvironment=displayedCustody==='PRIVATE · TEST'?2:displayedCustody==='PRIVATE · PROD'?3:null;
let items=[],nextContinuation=null,eligible=[],preview=null,receipt=null,receiptTarget=null,uncertain=false,busy=false,repairId=null,verifiedScope=null;
const hex=v=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const decimal=v=>typeof v==='string'&&/^(0|[1-9][0-9]{0,18})$/.test(v)&&BigInt(v)<=9223372036854775807n;
const opaque=v=>typeof v==='string'&&v.length>0&&v.length<=512&&!/[\u0000-\u001f\u007f]/.test(v);
const selected=()=>items[Number($('evidence').value)] ?? null;
const reason=()=>$('reason').value.trim();
const action=()=>Number($('action').value);
const target=()=>$('target').value||null;
const validReason=()=>reason().length>0&&reason().length<=512&&!/[\u0000-\u001f\u007f]/.test(reason());
function sync(){
  const e=selected(),signed=$('key').value.length>0,working=busy||uncertain||expectedEnvironment===null;
  const countValid=/^[1-5]$/.test($('count').value);
  for(const x of fields)$(x).disabled=busy||(uncertain&&x!=='key');
  $('evidence').disabled=working||!items.length;
  $('target').disabled=working||action()!==3||!eligible.length;
  $('inspect').disabled=working||!signed||!countValid;
  $('next').disabled=working||!signed||!opaque(nextContinuation)||!countValid;
  $('preview').disabled=working||!signed||!e||!hex(e.bodySha256)||!validReason()||(!e.jobId?action()!==1:![2,3].includes(action()));
  $('admit').disabled=working||!signed||!preview;
  $('status').disabled=busy||expectedEnvironment===null||!signed||!receipt;
}
function option(select,value,label){const e=document.createElement('option');e.value=value;e.textContent=label;$(select).append(e);}
function clearPreview(withTargets=true){preview=null;$('preview-result').textContent='';if(withTargets){eligible=[];$('target').replaceChildren();option('target','','Choose a target after preview');}}
function choose(){clearPreview();const e=selected();$('action').value=e?.jobId?'3':'1';repairId=e?crypto.randomUUID():null;sync();}
async function call(path,body){
  const controller=new AbortController(), timeout=setTimeout(()=>controller.abort(),55000);
  try{const r=await fetch(base+path,{method:'POST',credentials:'omit',redirect:'error',mode:'same-origin',cache:'no-store',signal:controller.signal,
    headers:{Authorization:'Bearer '+$('key').value,'Content-Type':'application/json','X-Intelliman-Operation':'dead-letter'},body:JSON.stringify(body)});
    if(!r.ok)throw new Error('Request not confirmed');return await r.json();
  }finally{clearTimeout(timeout);}
}
function bind(id,label,fn){$(id).addEventListener('click',async()=>{if(busy||$(id).disabled)return;busy=true;$('busy').textContent=label;$('error').textContent='';sync();
  try{await fn();}catch{$('error').textContent=uncertain?'Outcome unconfirmed. Read the retained receipt; do not submit again.':'Request unavailable or no longer verified. No repeat was attempted.';}
  finally{busy=false;$('busy').textContent='';sync();}});}
function same(e,r){return JSON.stringify(e)===JSON.stringify(r);}
// Environment and queue are numeric enums on the existing browser wire.
// Only the safe label is in the shell. Namespace stays in its already-private
// evidence object and is checked for consistent selection, never rendered.
function validScope(s){return expectedEnvironment!==null&&s&&typeof s==='object'&&!Array.isArray(s)
  &&s.environment===expectedEnvironment&&s.queue===1&&s.queueName==='dispatchpostcommand'
  &&typeof s.namespaceAlias==='string'&&/^[a-z][a-z0-9-]{4,48}[a-z0-9]$/.test(s.namespaceAlias);}
function sameScope(a,b){return a.environment===b.environment&&a.queue===b.queue&&a.queueName===b.queueName&&a.namespaceAlias===b.namespaceAlias;}
function validEvidence(e){return e&&e.sequenceNumber==='-1'&&hex(e.evidenceId)&&opaque(e.evidenceReference)&&hex(e.brokerMessageIdSha256)
  &&(e.bodySha256===null||hex(e.bodySha256))&&validScope(e.scope)&&[0,1,2,3].includes(e.kind)
  &&decimal(e.bodyLength)&&decimal(e.deliveryCount)&&(e.jobId===null||hex(e.jobId));}
async function scan(continuation){
  if(continuation===null)verifiedScope=null;
  items=[];nextContinuation=null;clearPreview();$('evidence').replaceChildren();$('listing').textContent='';
  const v=await call('inspect',{continuation,maximumMessages:$('count').value});
  if(!Array.isArray(v.items)||v.items.length>5||v.items.some(e=>!validEvidence(e))||v.nextSequence!==null
    ||!(v.continuation===undefined||v.continuation===null||opaque(v.continuation))
    ||(v.continuation!=null&&v.continuation===continuation)
    ||new Set(v.items.map(e=>e.evidenceId)).size!==v.items.length)throw Error();
  const first=v.items[0]?.scope;
  if(first&&(v.items.some(e=>!sameScope(first,e.scope))||(verifiedScope&&!sameScope(first,verifiedScope))))throw Error();
  if(first&&!verifiedScope)verifiedScope={...first};
  items=v.items;nextContinuation=v.continuation??null;
  const kinds=['Unknown','Malformed','Delivery limit','Expired'];
  for(let i=0;i<items.length;i++){const e=items[i];option('evidence',String(i),'Evidence '+e.evidenceId+' · '+kinds[Number(e.kind)]+' · attempts '+e.deliveryCount+(e.jobId?' · job '+e.jobId:' · no verified job')+(e.bodySha256===null?' · body omitted; inspection only (no preview)':''));}
  if(items.length)$('evidence').value='0';$('listing').textContent=items.length+' item(s) in this bounded page. Empty does not prove permanent absence.';choose();
}
bind('inspect','Inspecting first page…',()=>scan(null));
bind('next','Inspecting next page…',async()=>{if(!opaque(nextContinuation))return;await scan(nextContinuation);});
for(const key of ['count','reason'])$(key).addEventListener('input',()=>{if(key==='reason')clearPreview(false);sync();});
$('key').addEventListener('input',()=>{if(!uncertain){items=[];nextContinuation=null;verifiedScope=null;receipt=null;$('evidence').replaceChildren();$('listing').textContent='';$('receipt').textContent='';choose();}sync();});
$('evidence').addEventListener('change',choose);
$('action').addEventListener('change',()=>{clearPreview();sync();});
$('target').addEventListener('change',()=>{clearPreview(false);sync();});
bind('preview','Checking exact repair evidence…',async()=>{
  const e=selected(),a=action(),why=reason(),t=a===3?target():null,id=repairId;clearPreview(false);
  const v=await call('preview',{evidence:e,action:a,repairId:id,reason:why,targetKey:t});
  if(v.executionAvailable!==false||!v.request||!v.preview||!same(e,v.request.evidence)||Number(v.request.action)!==a||v.request.targetKey!==t||!same(e,v.preview.evidence)||Number(v.preview.action)!==a||typeof v.request.receiptReference!=='string'||!/^\d+\.[a-f0-9]{64}$/.test(v.request.receiptReference))throw Error();
  const p=v.preview;
  if(a===3){const rows=p.eligibleTargets;if(!Array.isArray(rows)||rows.length>32||rows.some(r=>!hex(r.targetKey)||!decimal(r.version)||!decimal(r.operationIndex)||!decimal(r.attempts))||new Set(rows.map(r=>r.targetKey)).size!==rows.length)throw Error();
    eligible=rows;$('target').replaceChildren();option('target','','Choose one eligible target');
    for(const r of rows)option('target',r.targetKey,r.targetKey+' · operation '+r.operationIndex+' · attempts '+r.attempts+' · version '+r.version);
    if(t&&!rows.some(r=>r.targetKey===t))throw Error();$('target').value=t||'';
  }
  if(a===1){$('preview-result').textContent='Malformed evidence verified for inspection only. No intent or delivery is available.';return;}
  if(!hex(p.ownershipSha256)||p.frozenJobId!==e.jobId)throw Error();
  if(a===3&&!t){$('preview-result').textContent='Choose one returned target and preview that exact target again.';return;}
  preview={repairId:id,reason:why,request:v.request,expectedOwnershipSha256:p.ownershipSha256,evidence:e};
  $('preview-result').textContent='Verified preview · receipt '+id+'. Record applies only to this exact evidence and selected target. It does not execute delivery.';
});
function show(v){
  // The durable row returns Guid N format, whereas crypto.randomUUID and
  // the requested JSON Guid use D format. Compare the exact canonical ID
  // without altering the retained request/receipt or allowing another ID.
  if(!receipt||!v||typeof v.repairId!=='string'||!/^([a-f0-9]{32})$/.test(v.repairId)
    ||v.repairId!==receipt.repairId.replaceAll('-','')||v.jobId!==receipt.evidence.jobId||v.recorded!==true||v.executionAvailable!==false||v.originalNotSettledByOperator!==true)throw Error();
  if(v.targetKey!==receiptTarget||v.executableGrant!==Boolean(receiptTarget))throw Error();
  $('receipt').textContent='Recorded '+v.repairId+' · '+(v.executableGrant?'One exact target grant; execution separate.':'Reconciliation intent only.')+' Original dead-letter not settled by this console.';uncertain=false;
}
bind('admit','Recording selected intent…',async()=>{
  if(!preview||!confirm('Record repair intent '+preview.repairId+' for this exact evidence? No send or dead-letter settlement will occur. Reason: '+preview.reason))return;
  const p=preview;preview=null;receipt={repairId:p.repairId,evidence:p.evidence,expectedOwnershipSha256:p.expectedOwnershipSha256};receiptTarget=p.request.targetKey;uncertain=true;
  $('receipt').textContent='Outcome unconfirmed · receipt '+receipt.repairId+'. Read recorded status before another action.';
  show(await call('admit',{repairId:p.repairId,reason:p.reason,request:p.request,expectedOwnershipSha256:p.expectedOwnershipSha256,confirm:true}));
  choose();
});
bind('status','Reading recorded intent…',async()=>{show(await call('status',receipt));choose();});
clearPreview();sync();
""";
}
