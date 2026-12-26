'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const {readFileSync}=require('node:fs');
const {resolve}=require('node:path');
const {runInNewContext}=require('node:vm');
const source=readFileSync(resolve(__dirname,'../../src/Intelliman.Server/Recovery/DeadLetterBrowserAssets.cs'),'utf8').replaceAll('\r\n','\n');
const html=source.split('internal const string Html = """\n')[1].split('\n""";')[0];
const js=source.split('internal const string Js = """\n')[1].split('\n""";')[0];
const base='/operator/dead-letter/ui/',job='a'.repeat(64),target='b'.repeat(64),owner='c'.repeat(64),id='10000000-0000-4000-8000-000000000001';
const evidence={scope:{environment:2,namespaceAlias:'fixture-test-bus',queue:1,queueName:'dispatchpostcommand'},sequenceNumber:'-1',evidenceId:'1'.repeat(64),evidenceReference:'opaque-point-fixture',bodySha256:'d'.repeat(64),bodyLength:'200',kind:2,deliveryCount:'10',jobId:job,brokerMessageIdSha256:'e'.repeat(64)};
class Element {
  constructor(){this.value='';this.textContent='';this.children=[];this.disabled=false;this.events={};}
  addEventListener(k,fn){this.events[k]=fn;}
  append(v){if(!this.children.length)this.value=String(v.value);this.children.push(v);}
  replaceChildren(){this.children=[];this.value='';}
  async fire(k='click'){if(!this.disabled||k!=='click')await this.events[k]?.();}
}
function fixture(label='TEST'){
  const elements=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],new Element()]));
  const $=id=>{assert.ok(elements.has(id),id);return elements.get(id);};
  $('custody').textContent='PRIVATE · '+label;$('count').value='5';$('action').value='1';
  const requests=[],responses=[],confirms=[],failures=[];
  function reply(path,body,response,status=200){responses.push({path,body,response,status});}
  const fetch=async(path,r)=>{try{
    const exp=responses.shift();assert.ok(exp,'Unexpected '+path);requests.push(path);
    assert.equal(path,base+exp.path);assert.equal(r.method,'POST');assert.equal(r.headers.Authorization,'Bearer fixture');
    assert.equal(r.headers['X-Intelliman-Operation'],'dead-letter');assert.equal(r.credentials,'omit');assert.equal(r.redirect,'error');assert.equal(r.mode,'same-origin');
    assert.deepEqual(JSON.parse(r.body),exp.body);return {ok:exp.status<300,status:exp.status,json:async()=>exp.response};
  }catch(error){failures.push(error.message);throw error;}};
  let n=0;runInNewContext(js,{document:{getElementById:$,createElement:()=>new Element()},fetch,AbortController,setTimeout,clearTimeout,
    crypto:{randomUUID:()=>id.replace(/.$/,String(++n))},confirm:()=>{assert.ok(confirms.length);return confirms.shift();}});
  const change=async(k,v,event='input')=>{$(k).value=v;await $(k).fire(event);};const click=k=>$(k).fire();
  async function load(e=evidence){await change('key','fixture');reply('inspect',{continuation:null,maximumMessages:'5'},{items:[e],nextSequence:null,continuation:'opaque-next-fixture'});await click('inspect');await change('reason','fixture review');}
  const req=(e=evidence,a=3,t=null)=>({evidence:e,action:a,receiptReference:'1234567890.'+'f'.repeat(64),targetKey:t});
  function preview(e=evidence,a=3,t=null){const r=req(e,a,t);return {request:r,preview:{evidence:e,action:a,frozenJobId:e.jobId,ownershipSha256:e.jobId?owner:null,eligibleTargets:a===3?[{targetKey:target,operationIndex:'0',version:'9007199254740995',attempts:'3'}]:null},executionAvailable:false};}
  const verified={repairId:id.replaceAll('-',''),jobId:job,recorded:true,targetKey:target,executableGrant:true,executionAvailable:false,originalNotSettledByOperator:true};
  return {$,requests,responses,confirms,failures,reply,change,click,load,req,preview,verified};
}
test('preserves opaque evidence and exact durable version, demands selected target preview, and reconciles ambiguous recording without execution',async()=>{
  const f=fixture();await f.load();assert.ok(f.$('evidence').children[0].textContent.includes(evidence.evidenceId));
  f.reply('preview',{evidence,action:3,repairId:id,reason:'fixture review',targetKey:null},f.preview());await f.click('preview');
  assert.ok(f.$('admit').disabled);assert.match(f.$('target').children[1].textContent,/9007199254740995/);
  await f.change('target',target,'change');f.reply('preview',{evidence,action:3,repairId:id,reason:'fixture review',targetKey:target},f.preview(evidence,3,target));await f.click('preview');
  assert.equal(f.$('admit').disabled,false);f.confirms.push(false);await f.click('admit');assert.equal(f.requests.length,3);
  f.confirms.push(true);f.reply('admit',{repairId:id,reason:'fixture review',request:f.req(evidence,3,target),expectedOwnershipSha256:owner,confirm:true},{},503);await f.click('admit');
  assert.ok(f.$('admit').disabled);assert.ok(f.$('inspect').disabled);assert.match(f.$('receipt').textContent,/Outcome unconfirmed/);await f.click('admit');assert.equal(f.requests.length,4);
  f.reply('status',{repairId:id,evidence,expectedOwnershipSha256:owner},f.verified);await f.click('status');assert.match(f.$('receipt').textContent,/Recorded.*execution separate/);assert.equal(f.$('inspect').disabled,false);assert.ok(f.$('admit').disabled);
  assert.equal(f.responses.length,0);assert.deepEqual(f.failures,[]);assert.deepEqual(f.confirms,[]);assert.ok(f.requests.every(p=>!p.endsWith('/execute')));
});
test('malformed evidence is inspect-only and rejected preview restores controls without retry',async()=>{
  const f=fixture(),e={...evidence,jobId:null,kind:1};await f.load(e);
  assert.equal(f.$('action').value,'1');f.reply('preview',{evidence:e,action:1,repairId:id,reason:'fixture review',targetKey:null},f.preview(e,1));await f.click('preview');
  assert.ok(f.$('admit').disabled);assert.match(f.$('preview-result').textContent,/inspection only/);
  f.reply('preview',{evidence:e,action:1,repairId:id,reason:'fixture review',targetKey:null},{},409);await f.click('preview');
  assert.ok(f.$('admit').disabled);assert.equal(f.$('preview').disabled,false);assert.equal(f.$('busy').textContent,'');assert.match(f.$('error').textContent,/No repeat/);
  assert.deepEqual(f.failures,[]);assert.equal(f.responses.length,0);
});

test('next page passes the opaque continuation exactly and rejects a repeated or malformed cursor',async()=>{
  const f=fixture();await f.load();
  f.reply('inspect',{continuation:'opaque-next-fixture',maximumMessages:'5'},
    {items:[],nextSequence:null});await f.click('next');
  assert.ok(f.$('next').disabled);assert.match(f.$('listing').textContent,/0 item/);
  f.reply('inspect',{continuation:null,maximumMessages:'5'},
    {items:[{...evidence,evidenceReference:''}],nextSequence:null,continuation:'opaque-next-fixture'});
  await f.click('inspect');assert.ok(f.$('preview').disabled);assert.match(f.$('error').textContent,/No repeat/);
  assert.deepEqual(f.failures,[]);assert.equal(f.responses.length,0);
});

test('omitted body evidence is labelled unavailable and cannot request preview or record',async()=>{
  const f=fixture();await f.load({...evidence,bodySha256:null,jobId:null,kind:1});
  assert.match(f.$('evidence').children[0].textContent,/body omitted/);
  assert.ok(f.$('preview').disabled);assert.ok(f.$('admit').disabled);
  await f.click('preview');assert.equal(f.requests.length,1);
  assert.deepEqual(f.failures,[]);assert.equal(f.responses.length,0);
});

test('different canonical recorded repair id keeps the uncertain fence',async()=>{
  const f=fixture();await f.load();
  await f.change('target',target,'change');
  // First preview is what establishes the eligible target selection.
  await f.change('target','','change');
  f.reply('preview',{evidence,action:3,repairId:id,reason:'fixture review',targetKey:null},f.preview());await f.click('preview');
  await f.change('target',target,'change');f.reply('preview',{evidence,action:3,repairId:id,reason:'fixture review',targetKey:target},f.preview(evidence,3,target));await f.click('preview');
  f.confirms.push(true);f.reply('admit',{repairId:id,reason:'fixture review',request:f.req(evidence,3,target),expectedOwnershipSha256:owner,confirm:true},
    {...f.verified,repairId:'2'.repeat(32)});await f.click('admit');
  assert.ok(f.$('inspect').disabled);assert.match(f.$('receipt').textContent,/Outcome unconfirmed/);
  f.reply('status',{repairId:id,evidence,expectedOwnershipSha256:owner},f.verified);await f.click('status');
  assert.equal(f.$('inspect').disabled,false);assert.deepEqual(f.failures,[]);
});

test('paired shell custody label gates evidence and refuses foreign or inconsistent private observations',async()=>{
  for(const label of ['TEST','PROD']){
    const f=fixture(label),scope={...evidence.scope,environment:label==='TEST'?2:3,namespaceAlias:'fixture-'+label.toLowerCase()+'-bus'};
    const own={...evidence,scope};await f.load(own);
    assert.equal(f.$('preview').disabled,false);
    assert.ok(!f.$('evidence').children[0].textContent.includes(scope.namespaceAlias));
    // A later page from another namespace is not a continuation under the
    // same private custody, even if the tier label matches.
    f.reply('inspect',{continuation:'opaque-next-fixture',maximumMessages:'5'},
      {items:[{...own,scope:{...scope,namespaceAlias:'fixture-other-bus'}}],nextSequence:null,continuation:null});
    await f.click('next');assert.ok(f.$('preview').disabled);assert.ok(f.$('admit').disabled);
    for(const bad of [
      {...scope,environment:label==='TEST'?3:2},{...scope,environment:String(scope.environment)},
      {...scope,queue:2},{...scope,queueName:'other-queue'},{...scope,namespaceAlias:'invalid/name'}
    ]){
      f.reply('inspect',{continuation:null,maximumMessages:'5'},{items:[{...own,scope:bad}],nextSequence:null,continuation:null});
      await f.click('inspect');assert.equal(f.$('evidence').children.length,0);assert.ok(f.$('preview').disabled);assert.ok(f.$('admit').disabled);
    }
    // Mixed same-label objects must not repopulate the action list.
    f.reply('inspect',{continuation:null,maximumMessages:'5'},{items:[own,{...own,evidenceId:'9'.repeat(64),scope:{...scope,namespaceAlias:'fixture-other-bus'}}],nextSequence:null});
    await f.click('inspect');assert.equal(f.$('evidence').children.length,0);assert.ok(f.$('preview').disabled);assert.deepEqual(f.failures,[]);
  }
  const invalid=fixture('UNKNOWN');await invalid.change('key','fixture');
  assert.equal(invalid.$('inspect').disabled,true);await invalid.click('inspect');assert.equal(invalid.requests.length,0);
});
