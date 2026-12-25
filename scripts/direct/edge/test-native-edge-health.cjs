'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {inspectHost}=require('./native-edge-health.cjs');

const local={platform:'linux',arch:'x64',uid:1002,freeMemory:123456,home:'/private/fictional'};
function deps(pods){
 const calls=[];
 return {calls,local,podman:async args=>{
  calls.push(args);
  if(args[0]==='info' && args[2].includes('Rootless'))return 'true linux amd64';
  if(args[0]==='info')return '/private/fictional/podman';
  assert.deepEqual(args,['pod','ps','--format','json']);
  return JSON.stringify(pods);
 },statfs:async root=>{assert.equal(root,'/private/fictional/podman');return {bavail:1000n,bsize:4096n};}};
}
test('aggregate actual owned and unrelated pod states without reading secrets or paths',async()=>{
 const d=deps([{Name:'intelliman-edge-test',Status:'Created'},{Name:'intelliman-edge-test-p-'+'a'.repeat(64),Status:'Stopped'},
  {Name:'unrelated-private-name',Status:'Running'},{Name:'intelliman-edge-prod',Status:'Running'}]);
 const out=await inspectHost('TEST',d);
 assert.equal(out.observedOwnPods,2);assert.equal(out.observedRunningPods,0);assert.equal(out.additionalPodCount,2);
 assert.equal(out.allOwnedPodsStopped,true);assert.equal(out.graphFreeBytes,4096000);
 assert.equal(d.calls.length,3);
 for(const privateValue of ['unrelated-private-name','intelliman-edge-prod','/private/fictional','intelliman-edge-test']) {
  assert.equal(JSON.stringify(out).includes(privateValue),false);
 }
});
test('a running or unknown owned pod is not called stopped; root or wrong architecture rejects',async()=>{
 const d=deps([{Name:'intelliman-edge-test',Status:'Running'},{Name:'intelliman-edge-test-p-'+'b'.repeat(64),Status:'Unknown'}]);
 const out=await inspectHost('TEST',d);
 assert.equal(out.allOwnedPodsStopped,false);assert.equal(out.observedRunningPods,1);assert.equal(out.unconfirmedOwnPods,1);
 await assert.rejects(()=>inspectHost('TEST',{...d,local:{...local,uid:0}}));
 await assert.rejects(()=>inspectHost('TEST',{...d,local:{...local,arch:'arm64'}}));
});
