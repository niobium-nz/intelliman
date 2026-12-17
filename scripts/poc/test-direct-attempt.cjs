'use strict';
const assert = require('node:assert/strict');
const {randomBytes, randomUUID} = require('node:crypto');
const {mkdtemp, readdir, rm} = require('node:fs/promises');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const test = require('node:test');
const {observe, snapshot} = require('./sender-destinations.cjs');
const {seal} = require('./direct-approval.cjs');
const {attempt} = require('./direct-attempt.cjs');

async function fixture(t) {
    const run = randomUUID();
    const root = await mkdtemp(join(tmpdir(), 'intelliman-direct-'));
    t.after(() => rm(root, {recursive:true, force:true}));
    const key = randomBytes(32);
    const group = {id:'11@g.us', subject:'Synthetic', announce:false, participants:[
        {id:'1@c.us', admin:'admin'}, {id:'2@lid', admin:'superadmin'}
    ]};
    const inventory = {
        '/api/sessions/default': {name:'default', status:'WORKING'},
        '/api/sessions/default/me': {id:'1@c.us'},
        '/api/default/groups': {[group.id]:group},
        '/api/default/groups/count': {count:1}
    };
    const read = async path => structuredClone(inventory[path]);
    const [entry] = await observe(read, key);
    const reference = 'test-sender-v1.' + entry.binding;
    const {stamp} = await snapshot(read, key, reference);
    const approval = JSON.parse(JSON.stringify(seal(key,run,reference,stamp)));
    const calls = [];
    const host = {
        run, root, key, approval, read, owned:async () => true,
        submit:async payload => {
            calls.push(payload);
            return {key:{fromMe:true, remoteJid:group.id, id:'test'}};
        }
    };
    const command = {jobId:run, text:'Intelliman TEST · ' + run + '\nKia ora 🌿'};
    const invoke = (change = {}, signal = AbortSignal.timeout(2000)) => attempt({...host,...change}, command, signal);
    return {run, root, group, calls, command, host, invoke};
}

test('concurrent claimants send once and a new instance cannot repeat an accepted trial', async t => {
    const {invoke, command, calls, group, root, run} = await fixture(t);
    const results = await Promise.all([invoke(), invoke(), invoke()]);
    assert.equal(results.filter(Boolean).length, 1);
    assert.equal(await invoke(), false);
    assert.deepEqual(calls, [{session:'default', chatId:group.id, text:command.text, linkPreview:false}]);
    assert.deepEqual(await readdir(root), ['f05-' + run]);
    assert.deepEqual(await readdir(join(root, 'f05-' + run)), []);
});

test('private configuration, exact text, sender and fresh approval are required before the attempt', async t => {
    const {invoke, command, calls, host, root, group} = await fixture(t);
    for (const wrong of [null, {}, {...command, chatId:group.id}, {...command, jobId:randomUUID()},
        {...command, text:command.text.trim()+' '}, {...command, text:'other'}]) {
        assert.equal(await attempt(host, wrong, AbortSignal.timeout(2000)), false);
    }
    assert.equal(await invoke({key:randomBytes(32)}), false);
    assert.equal(await invoke({run:'../other'}), false);
    assert.equal(await invoke({approval:null}), false);
    assert.equal(await invoke({owned:async () => false}), false);
    assert.equal(await invoke({}, AbortSignal.abort()), false);
    const controller = new AbortController();
    assert.equal(await invoke({read:async (path, signal) => {
        if (signal === controller.signal) controller.abort();
        return host.read(path);
    }}, controller.signal), false);
    group.participants.pop();
    assert.equal(await invoke(), false);
    assert.deepEqual(await readdir(root), []);
    assert.deepEqual(calls, []);
});

test('loss of ownership after reservation stops submission without removing the claim', async t => {
    const {invoke, calls} = await fixture(t);
    let checks = 0;
    assert.equal(await invoke({owned:async () => ++checks < 3}), false);
    assert.equal(checks, 3);
    assert.equal(await invoke(), false);
    assert.deepEqual(calls, []);
});

test('timeouts, missing or unrelated provider receipts cannot acknowledge or repeat a submission', async t => {
    for (const problem of ['abort', 'lost', 'missing', 'wrong-id', 'inbound', 'empty', 'ownership']) {
        const {invoke, host, calls} = await fixture(t);
        const controller = new AbortController();
        const submit = async (payload, signal) => {
            const result = await host.submit(payload);
            if (problem === 'lost') throw Error('mock response lost');
            if (problem === 'abort' && signal === controller.signal) controller.abort();
            if (problem === 'missing') return null;
            if (problem === 'empty') result.key.id = ' ';
            if (problem === 'inbound') result.key.fromMe = false;
            if (problem === 'wrong-id') result.key.remoteJid = '99@g.us';
            return result;
        };
        const owned = async () => problem !== 'ownership' || !calls.length;
        assert.equal(await invoke({submit, owned}, controller.signal), false, problem);
        assert.equal(await invoke(), false, problem);
        assert.equal(calls.length, 1, problem);
    }
});

test('invalid approval inputs and a changed eligibility check cannot grant delivery', async t => {
    const {host,group,run,calls,invoke} = await fixture(t);
    const [entry] = await observe(host.read,host.key);
    const reference = 'test-sender-v1.'+entry.binding;
    const {stamp} = await snapshot(host.read,host.key,reference);
    for (const args of [[host.key,run,'',stamp], [host.key,run,reference,''], [host.key,'../',reference,stamp],
        [null,run,reference,stamp], [host.key,run,reference,stamp,0]]) {
        assert.throws(()=>seal(...args));
    }
    let seen=0;
    const read=async path=>{
        if(path==='/api/default/groups' && ++seen===2) group.participants.push({id:'33@lid'});
        return host.read(path);
    };
    assert.equal(await invoke({read}),false);
    assert.equal(seen,2);
    assert.equal(calls.length,0);
});

test('an approval binds the exact audience even if size, name and administrators stay the same', async t => {
    const {group,calls,root,host,run,command} = await fixture(t);
    group.participants.push({id:'40@lid'});
    const [entry] = await observe(host.read,host.key);
    const reference='test-sender-v1.' + entry.binding;
    const {stamp} = await snapshot(host.read,host.key,reference);
    const approval = seal(host.key,run,reference,stamp);
    const raw = JSON.stringify(approval);
    assert.deepEqual(Object.keys(approval).sort(), ['at','audience','target']);
    for (const value of [reference,stamp,entry.binding,group.id,group.subject,run,command.text,'40@lid']) {
        assert.equal(raw.includes(value),false);
    }
    const invoke = () => attempt({...host,approval:JSON.parse(raw)},command,AbortSignal.timeout(2000));
    group.participants[2].id='41@lid';
    assert.equal(await invoke(),false);
    assert.equal(calls.length,0);
    assert.deepEqual(await readdir(root),[]);
    group.participants[2].id='40@lid';
    group.participants.reverse();
    assert.equal(await invoke(),true);
    assert.equal(calls.length,1);
});

test('changed run, expired, future, mixed or forged approvals cannot authorize a submission',async t=>{
    const {invoke,host,root,command,calls}=await fixture(t);
    const {approval:a}=host;
    const run=randomUUID();
    for (const fields of [{target:'0'.repeat(64)}, {at:a.at-10}, {at:String(a.at)}, {audience:'a'.repeat(64)}, {target:[]}]){
        assert.equal(await invoke({approval:{...a,...fields}}),false);
    }
    assert.equal(await attempt({...host,run},{jobId:run,text:command.text.replace(command.jobId,run)},AbortSignal.timeout(2000)),false);
    for (const now of [NaN,a.at-1,a.at+1800000]){
        assert.equal(await invoke({now:()=>now}),false);
    }
    assert.deepEqual(calls,[]);
    assert.deepEqual(await readdir(root),[]);
    assert.equal(await invoke({now:()=>a.at+1799999}),true);
});

test('expiration after reservation also stops the request and bars a subsequent replay',async t=>{
    const {invoke,host,calls}=await fixture(t);
    let time=host.approval.at;
    let checks=0;
    assert.equal(await invoke({now:()=>time,owned:async()=>{
        if (++checks===3) time+=1800000;
        return true;
    }}),false);
    assert.equal(checks,3);
    assert.equal(await invoke(),false);
    assert.equal(calls.length,0);
});
