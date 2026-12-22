'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const {bind,gate} = require('./reader-trial-gate.cjs');
const secret = 'K'.repeat(48);
const group = '12345@g.us';
const since = 2_000_000_000;
const challenge = '123456abcdef';
const scope = {stage:'TEST', key:secret, plan:{group, challenge, since, expires:since+90}};
const sign = bytes => crypto.createHmac('sha512', secret).update(bytes).digest('hex');
function entry(kind='text', overrides={}) {
    const payload = {from:group, id:kind+'-id', fromMe:false, timestamp:since, hasMedia:false,
        body:'Intelliman '+kind+' '+challenge, ...overrides};
    if (kind === 'photo') {
        payload.hasMedia = true;
        payload.media = {mimetype:'image/png', url:'http://127.0.0.1:3000/api/files/default/approved.png'};
        payload._data = {key:{fromMe:false, remoteJid:group, id:'approved'},
            message:{imageMessage:{caption:payload.body,mimetype:'image/png'}}};
    }
    return Buffer.from(JSON.stringify({session:'default',event:'message',payload}));
}
const offer=(guard, bytes)=>guard.offer(bytes,'sha512',sign(bytes));

test('requires TEST, a valid group, a bounded window and exactly one challenge',()=>{
    for (const env of [
        {...scope,stage:'PROD'}, {...scope,key:'short'},
        {...scope,plan:{...scope.plan,group:'not-a-group'}},
        {...scope,plan:{...scope.plan,expires:since+1801}},
        {...scope,plan:{...scope.plan,another:true}},
        {...scope,plan:{...scope.plan,since:since-1}}
    ]) assert.throws(()=>gate(env, async()=>204, ()=>since));
});

test('forwards only the exact two signed originals and makes no repeat after success', async()=>{
    const observed = [];
    const guard = gate(scope, async (bytes, proof) => { observed.push([bytes,proof]); return 204; }, ()=>since);
    assert.equal(await guard.offer(entry(),'sha512','0'.repeat(128)),404);
    assert.equal(await offer(guard,entry('text',{from:'999@g.us'})),204);
    assert.equal(await offer(guard,entry('text',{body:'Something else'})),204);
    assert.equal(await offer(guard,entry('text',{fromMe:true})),204);
    assert.equal(await offer(guard,entry('text',{timestamp:since-1})),204);
    assert.equal(await offer(guard,entry('text',{timestamp:since+20})),204);
    assert.equal(await offer(guard,entry('text',{isGroupStatus:true})),204);
    assert.deepEqual(observed, []);
    const text = entry(), photo = entry('photo');
    assert.equal(await offer(guard,text),204);
    assert.equal(await offer(guard,text),204);
    assert.equal(await offer(guard,entry('photo',{id:'text-id'})),204);
    assert.equal(await offer(guard,photo),204);
    assert.equal(await offer(guard,photo),410);
    assert.deepEqual(observed, [[text,sign(text)],[photo,sign(photo)]]);
    assert.deepEqual(guard.status(),{attempted:2,listenerAcknowledged:2,uncertain:false});
    assert.deepEqual(guard.receipt().map(x=>[x.kind,x.providerId,x.acknowledged]),
        [['text','text-id',true],['photo','photo-id',true]]);
    assert.equal(guard.receipt()[1].imagePath,'/api/files/default/approved.png');
    assert.equal(JSON.stringify(guard.receipt()).includes(challenge),false);
});

test('outside its closed time window or after uncertain upstream result it never resends', async()=>{
    let now=since-1,calls=0;
    const guard = gate(scope,async()=>{ calls++; throw Error(); },()=>now);
    assert.equal(await offer(guard,entry()),410);
    assert.equal(calls,0);
    now=since;
    assert.equal(await offer(guard,entry()),503);
    assert.equal(await offer(guard,entry('photo')),410);
    assert.deepEqual(guard.status(),{attempted:1,listenerAcknowledged:0,uncertain:true});
    const fresh=gate(scope,async()=>{calls++; return 204;},()=>now);
    now=since+91;
    assert.equal(await offer(fresh,entry()),410);
    assert.equal(calls,1);
});

test('allows two samples near the full limit, with a hard cutoff even after a clock correction', async()=>{
    const wide = {...scope, plan:{...scope.plan, expires:since+1800}};
    let now=since,elapsed=0;
    const guard=gate(wide,async()=>204,()=>now,()=>elapsed);
    assert.equal(await offer(guard,entry()),204);
    now=since+1799; elapsed=1799;
    assert.equal(await offer(guard,entry('photo',{timestamp:since+1800})),204);
    assert.equal(guard.status().listenerAcknowledged,1);
    assert.equal(await offer(guard,entry('photo',{timestamp:since+1799})),204);
    assert.equal(guard.status().listenerAcknowledged,2);

    now=since; elapsed=0;
    const wall=gate(wide,async()=>204,()=>now,()=>elapsed);
    now=since+1800;
    assert.equal(await offer(wall,entry()),410);
    now=since; elapsed=0;
    const rollback=gate(wide,async()=>204,()=>now,()=>elapsed);
    now=since+1799; elapsed=1800;
    assert.equal(await offer(rollback,entry()),410);
    assert.equal(rollback.status().attempted,0);
});

test('claims the event before I/O and does not publish a duplicate while the first is pending', async()=>{
    let calls=0,resolve;
    const hold=new Promise(r=>{resolve=r;});
    const guard=gate(scope,async()=>{calls++;return hold;},()=>since);
    const first=offer(guard,entry());
    assert.equal(await offer(guard,entry()),204);
    assert.equal(await offer(guard,entry('photo')),409);
    assert.equal(calls,1);
    resolve(204);
    assert.equal(await first,204);
});

test('the temporary receipt requires its own operator key even on loopback', async()=>{
    const operator='o'.repeat(40);
    const now=Math.floor(Date.now()/1000);
    const server=bind({...scope,operator,plan:{...scope.plan,since:now+3,expires:now+35}},0);
    try{
        await new Promise((ok,fail)=>{server.once('listening',ok);server.once('error',fail);});
        const base='http://127.0.0.1:'+server.address().port;
        for(const value of [undefined,'Bearer '+secret,'Bearer '+'p'.repeat(40)]){
            const r=await fetch(base+'/receipt',value ? {headers:{Authorization:value}} : {});
            assert.equal(r.status,404);
        }
        const r=await fetch(base+'/receipt',{headers:{Authorization:'Bearer '+operator}});
        assert.equal(r.status,200);
        assert.equal(r.headers.get('cache-control'),'no-store');
        assert.deepEqual(await r.json(),[]);
    }finally{
        await new Promise(resolve=>server.close(resolve));
    }
});
