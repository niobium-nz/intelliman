'use strict';
const assert = require('node:assert/strict');
const {test} = require('node:test');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const {runInNewContext} = require('node:vm');
const source=readFileSync(resolve(__dirname,'../../src/Intelliman.Server/Dashboard/DashboardAssets.cs'),'utf8').replaceAll('\r\n','\n');
const html=source.split('internal const string Html = """\n')[1].split('\n""";')[0];
const js=source.split('internal const string Js = """\n')[1].split('\n""";')[0];
const job='a'.repeat(64),target='b'.repeat(64),job2='c'.repeat(64),target2='d'.repeat(64),receipt='10000000-0000-4000-8000-000000000001';
const base='/operator/dashboard/api/',recovery='/operator/recovery/',replay=recovery+'replay/';
class Element {
  constructor(){this.value='';this.textContent='';this.children=[];this.disabled=false;this.events={};}
  addEventListener(k,fn){this.events[k]=fn;}
  append(v){if(!this.children.length&&v.value!=='')this.value=String(v.value);this.children.push(v);}
  replaceChildren(){this.children=[];this.value='';}
  async fire(k='click'){if(!this.disabled||k!=='click')await this.events[k]?.();}
}
function fixture(){
  const elements=new Map([...html.matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],new Element()]));
  const $=id=>{assert.ok(elements.has(id),id);return elements.get(id);};
  const requests=[],responses=[],confirms=[],failures=[];
  const future=(path,body,purpose,response={},status=200)=>responses.push({path,body,purpose,response,status});
  const fetch=async(path,r)=>{try {
    requests.push({path,...r});
    const expected=responses.shift();assert.ok(expected,'Unexpected request '+path);
    assert.equal(path,expected.path);
    assert.equal(r.method,expected.body===undefined?'GET':'POST');
    assert.equal(r.headers.Authorization,'Bearer synthetic-test-key');
    assert.equal(r.headers['X-Intelliman-Operation'],expected.purpose);
    assert.equal(r.credentials,'omit');assert.equal(r.redirect,'error');assert.equal(r.mode,'same-origin');
    assert.deepEqual(r.body===undefined?undefined:JSON.parse(r.body),expected.body);
    return {ok:expected.status<300,status:expected.status,json:async()=>{if(expected.response?.__fixtureMalformedJson)throw new SyntaxError('invalid fixture JSON');return expected.response;}};
    } catch (error) { failures.push(error.message); throw error; }
  };
  let n=0;
  runInNewContext(js,{document:{getElementById:$,createElement:()=>new Element()},fetch,
    crypto:{randomUUID:()=>receipt.replace(/.$/,String(++n))},
    confirm:prompt=>{assert.ok(prompt);assert.ok(confirms.length,'Unplanned confirmation');return confirms.shift();}});
  const change=async(k,v,event='input')=>{$(k).value=v;await $(k).fire(event);};
  const click=k=>$(k).fire();
  const jobView=(jid,tid,stage='Dispatch',state='ActionRequired')=>({jobId:jid,stage,capturedAt:'2026-12-01',status:{state,completedTargets:0,totalTargets:stage==='Preprocess'?0:1},targets:stage==='Preprocess'?[]:[{targetKey:tid,groupAlias:'group',state,operationCount:1,acceptedOperations:0}]});
  const statusView=(environment,jobs=[])=>({environment,sourceKey:'1-source',routeId:'route',sourceKind:'WhatsApp',
    source:{available:true,lastObservedAt:null,lastPagePollCompletedAt:null},sourceObservationListingComplete:true,jobListingComplete:true,
    cloudDispatcher:'Unavailable',edgeRoleSource:'Unavailable',sender:'Working',reader:'Unavailable',jobs});
  async function load(environment='TEST'){
    await change('key','synthetic-test-key');
    future(base+'catalog',undefined,undefined,[{environment,sourceKey:'1-source',routeId:'route',sourceKind:'WhatsApp'}]);
    await click('connect');
    assert.equal($('route').children.length,1);
    future(base+'status',{environment,sourceKey:'1-source',routeId:'route',jobId:null,targetKey:null},'dashboard',
      statusView(environment,[jobView(job,target),jobView(job2,target2),jobView('e'.repeat(64),'f'.repeat(64),'Preprocess'),jobView('1'.repeat(64),'2'.repeat(64),'Dispatch','Unavailable')]));
    await click('refresh');
    assert.equal($('action-target').children.length,2);
    await change('reason','fixture recovery');
  }
  const selection={reason:'fixture recovery',sourceKey:'1-source',jobId:job,targetKey:target};
  const status=(state=0,ambiguous=false)=>({replayId:receipt,originalJobId:job,targetKey:target,state,acceptedOperations:0,totalOperations:1,ambiguous,custodyRecorded:true});
  return {$,requests,responses,confirms,failures,future,change,click,load,selection,status,statusView,jobView};
}
test('reads only, scopes action target, requires explicit gate confirmation, and preserves missing response',async()=>{
  const f=fixture();await f.load();
  assert.equal(f.requests.length,2);assert.ok(f.$('pause').disabled);
  f.future(recovery+'admission',undefined,undefined,{paused:false,version:3});
  await f.click('admission');assert.equal(f.$('pause').disabled,false);assert.ok(f.$('resume').disabled);
  f.confirms.push(false);await f.click('pause');assert.equal(f.requests.length,3);
  f.confirms.push(true);f.future(recovery+'admission/pause',{actionId:receipt,reason:'fixture recovery'},'pause',{},503);
  await f.click('pause');assert.match(f.$('action-result').textContent,/Outcome unconfirmed.*10000000/);
  assert.ok(f.$('pause').disabled);assert.ok(f.$('resume').disabled);
  await f.click('pause');assert.equal(f.requests.length,4);assert.equal(f.responses.length,0);assert.deepEqual(f.failures,[]);assert.deepEqual(f.confirms,[]);
});
test('same-job resume sends exact selected immutable keys, not raw content, and clears stale choices',async()=>{
  const f=fixture();await f.load();f.confirms.push(true);
  f.future(recovery+'resume-job',{...f.selection,actionId:receipt,confirm:true},'recovery',{targetKey:target,outcome:0,acceptedOperations:1});
  await f.click('resume-job');assert.match(f.$('action-result').textContent,/Provider accepted \(not phone delivery\)/);
  assert.ok(f.$('resume-job').disabled);await f.click('resume-job');assert.equal(f.requests.length,3);assert.equal(f.responses.length,0);assert.deepEqual(f.failures,[]);assert.deepEqual(f.confirms,[]);
});
test('deliberate replay uses exact preview, explicit separately confirmed intent, status before execution, no repeat on unknown',async()=>{
  const f=fixture();await f.load();await f.click('new-replay');
  assert.equal(f.$('replay-id').value,receipt);assert.equal(f.requests.length,2);
  f.future(replay+'preview',{...f.selection,replayId:receipt},'recovery',{replayId:receipt,originalJobId:job,targetKey:target,evidenceSha256:'e'.repeat(64),operationCount:1});
  await f.click('replay-preview');assert.equal(f.$('replay-admit').disabled,false);assert.ok(f.$('replay-execute').disabled);
  f.confirms.push(true);f.future(replay+'admit',{...f.selection,replayId:receipt,expectedEvidenceSha256:'e'.repeat(64),confirm:true},'recovery',f.status(),201);
  await f.click('replay-admit');assert.match(f.$('replay-result').textContent,/Ready/);assert.ok(f.$('replay-execute').disabled);
  f.future(replay+'status',{replayId:receipt},'recovery',f.status());await f.click('replay-status');assert.equal(f.$('replay-execute').disabled,false);
  f.confirms.push(true);f.future(replay+'execute',{replayId:receipt,confirm:true},'recovery',{},503);await f.click('replay-execute');
  assert.match(f.$('replay-result').textContent,/Outcome unconfirmed/);assert.ok(f.$('replay-execute').disabled);await f.click('replay-execute');assert.equal(f.requests.length,6);
  f.future(replay+'status',{replayId:receipt},'recovery',f.status(3,true));await f.click('replay-status');assert.match(f.$('replay-result').textContent,/Uncertain/);assert.ok(f.$('replay-execute').disabled);
  assert.equal(f.responses.length,0);assert.deepEqual(f.failures,[]);assert.deepEqual(f.confirms,[]);
});
test('changed selection or reason invalidates preview; mismatched or ambiguous replay receipt cannot execute',async()=>{
  const f=fixture();await f.load();await f.click('new-replay');
  f.future(replay+'preview',{...f.selection,replayId:receipt},'recovery',{replayId:receipt,originalJobId:job,targetKey:target,evidenceSha256:'e'.repeat(64),operationCount:1});
  await f.click('replay-preview');await f.change('reason','changed');assert.ok(f.$('replay-admit').disabled);
  f.future(replay+'status',{replayId:receipt},'recovery',f.status());await f.click('replay-status');assert.equal(f.$('replay-execute').disabled,false);
  await f.change('action-target','1','change');assert.ok(f.$('replay-execute').disabled);
  f.future(replay+'status',{replayId:receipt},'recovery',f.status());await f.click('replay-status');assert.ok(f.$('replay-execute').disabled);
  await f.change('key','');assert.ok(f.$('replay-status').disabled);assert.ok(f.$('resume-job').disabled);
  assert.equal(f.responses.length,0);assert.deepEqual(f.failures,[]);assert.deepEqual(f.confirms,[]);
});

test('only the single returned owning scope is displayed, in either environment',async()=>{
  for(const environment of ['TEST','PROD']){
    const f=fixture();await f.load(environment);
    assert.equal(f.$('scope').textContent,'PRIVATE · '+environment);
    assert.equal(f.requests.length,2);assert.deepEqual(f.failures,[]);
  }
});
test('mixed, duplicate, malformed or empty catalog never enables scope-specific controls',async()=>{
  const testRoute={environment:'TEST',sourceKey:'1-source',routeId:'route',sourceKind:'WhatsApp'}, prodRoute={...testRoute,environment:'PROD'};
  for(const rows of [[testRoute,prodRoute],[testRoute,testRoute],[{...testRoute,environment:'LOCAL'}],
    [{...testRoute,sourceKey:'1-invalid space'}],[{...testRoute,sourceKey:'1-'+ 'x'.repeat(129)}],
    [{...testRoute,sourceKey:'1-source\n'}],[{...testRoute,routeId:'x/y'}],[{...testRoute,sourceKind:'FacebookPage'}],
    [{...testRoute,sourceKey:'2-page'}],[{...testRoute,sourceKind:undefined}],[null],[]]){
    const f=fixture();await f.change('key','synthetic-test-key');
    f.future(base+'catalog',undefined,undefined,rows);
    await f.click('connect');
    assert.equal(f.$('route').children.length,0);
    assert.equal(f.$('scope').textContent,'PRIVATE · OWNED SCOPE');
    assert.ok(f.$('admission').disabled&&f.$('pause').disabled&&f.$('refresh').disabled);
    await f.click('admission');assert.equal(f.requests.length,1);
    assert.deepEqual(f.failures,[]);
  }
});
test('foreign, malformed or partially invalid status disables all scope-specific controls before rendering',async()=>{
  for(const receipt of [
    f=>null, f=>({}), f=>({__fixtureMalformedJson:true}), f=>({...f.statusView('PROD'),sourceKind:'FacebookPage'}),
    f=>f.statusView('TEST'), f=>({...f.statusView('PROD'),source:null}),
    f=>f.statusView('PROD',[f.jobView(job,target),{...f.jobView(job2,target2),targets:[null]}]),
    f=>f.statusView('PROD',[f.jobView(job,target),f.jobView(job,target2)]),
    f=>f.statusView('PROD',[f.jobView(job,target),{...f.jobView(job2,target2),stage:'Unknown'}])
  ]){
    const f=fixture();await f.load('PROD');
    f.future(recovery+'admission',undefined,undefined,{paused:false,version:3});await f.click('admission');
    assert.equal(f.$('pause').disabled,false);
    f.future(base+'status',{environment:'PROD',sourceKey:'1-source',routeId:'route',jobId:null,targetKey:null},'dashboard',receipt(f));
    await f.click('refresh');
    assert.equal(f.$('jobs').children.length,0);
    assert.equal(f.$('route').children.length,0);
    assert.equal(f.$('scope').textContent,'PRIVATE · OWNED SCOPE');
    assert.ok(f.$('resume-job').disabled&&f.$('pause').disabled&&f.$('admission').disabled);
    assert.deepEqual(f.failures,[]);
  }
});
test('ordinary unavailable status preserves catalog but clears stale admission and job choices',async()=>{
  const f=fixture();await f.load();
  f.future(recovery+'admission',undefined,undefined,{paused:false,version:3});await f.click('admission');
  assert.equal(f.$('pause').disabled,false);
  f.future(base+'status',{environment:'TEST',sourceKey:'1-source',routeId:'route',jobId:null,targetKey:null},'dashboard',{},503);
  await f.click('refresh');assert.equal(f.$('route').children.length,1);
  assert.equal(f.$('scope').textContent,'PRIVATE · TEST');
  assert.ok(f.$('pause').disabled&&f.$('resume-job').disabled);
  assert.equal(f.$('admission').disabled,false);assert.deepEqual(f.failures,[]);
});

test('status receipt must match exact optional requested job and target filters before enabling controls',async()=>{
  const cases=[
    {job, target:null, rows:f=>[f.jobView(job2,target2)], valid:false},
    {job, target, rows:f=>[f.jobView(job,target2)], valid:false},
    {job, target, rows:f=>[{...f.jobView(job,target),status:{state:'Pending',completedTargets:0,totalTargets:2},targets:[...f.jobView(job,target).targets,...f.jobView(job,target2).targets]}], valid:false},
    {job, target, rows:f=>[f.jobView(job,target,'Preprocess')], valid:false},
    {job:null, target, rows:f=>[], valid:false},
    {job:'bad', target:null, rows:f=>[], valid:false},
    {job, target:'bad', rows:f=>[], valid:false},
    {job, target:null, rows:f=>[f.jobView(job,target2)], valid:true, choices:1},
    {job, target, rows:f=>[f.jobView(job,target)], valid:true, choices:1},
    {job, target, rows:f=>[], valid:true, choices:0},
  ];
  for(const scenario of cases){
    const f=fixture();await f.load();
    f.future(recovery+'admission',undefined,undefined,{paused:false,version:3});await f.click('admission');
    await f.change('job',scenario.job||'');await f.change('target',scenario.target||'');
    f.future(base+'status',{environment:'TEST',sourceKey:'1-source',routeId:'route',jobId:scenario.job,targetKey:scenario.target},'dashboard',f.statusView('TEST',scenario.rows(f)));
    await f.click('refresh');
    assert.equal(f.$('route').children.length,scenario.valid?1:0,JSON.stringify(scenario));
    assert.equal(f.$('action-target').children.length,scenario.valid?scenario.choices:0);
    if(!scenario.valid){
      assert.equal(f.$('jobs').children.length,0);
      assert.ok(f.$('resume-job').disabled&&f.$('pause').disabled&&f.$('admission').disabled);
    }
    assert.deepEqual(f.failures,[]);
  }
});

test('audit-only replay receipt shows only redacted non-executable custody state',async()=>{
  const f=fixture();await f.load();await f.click('new-replay');
  const good={replayId:receipt,state:5,originalJobId:null,targetKey:null,acceptedOperations:null,totalOperations:null,ambiguous:false,claimExpiresAt:null,custodyRecorded:false};
  f.future(replay+'status',{replayId:receipt},'recovery',good);
  await f.click('replay-status');assert.match(f.$('replay-result').textContent,/AwaitingCustody/);
  assert.doesNotMatch(f.$('replay-result').textContent,new RegExp(job+'|'+target));
  assert.ok(f.$('replay-execute').disabled);
  for(const bad of [{...good,originalJobId:job},{...good,targetKey:target},{...good,custodyRecorded:true},{...good,totalOperations:1},{...good,replayId:'00000000-0000-0000-0000-000000000000'}]){
    f.future(replay+'status',{replayId:receipt},'recovery',bad);await f.click('replay-status');
    assert.match(f.$('replay-result').textContent,/Unavailable/);
    assert.doesNotMatch(f.$('replay-result').textContent,new RegExp(job+'|'+target));
    assert.ok(f.$('replay-execute').disabled);
  }
  assert.deepEqual(f.failures,[]);assert.equal(f.responses.length,0);
});
