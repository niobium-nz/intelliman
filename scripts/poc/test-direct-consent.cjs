// IM-103 #9. Synthetic operator and sender. Only a new disposable directory is used.
'use strict';
const assert = require('node:assert/strict');
const {randomBytes, randomUUID} = require('node:crypto');
const fs = require('node:fs/promises');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const test = require('node:test');
const {observe} = require('./sender-destinations.cjs');
const {createConsent, readConsent} = require('./direct-consent.cjs');
const {attempt} = require('./direct-attempt.cjs');
const createQueueAccess = require('./sender-queue.cjs');
const createConsumer = require('./queue-consumer.cjs');
const consent = require('./direct-consent.cjs');
const approval = require('./direct-approval.cjs');

async function fixture(t) {
    const root = await fs.mkdtemp(join(tmpdir(),'im103-consent-'));
    t.after(()=>fs.rm(root,{recursive:true,force:true}));
    const key = randomBytes(32);
    const run = randomUUID();
    const grant = randomBytes(32).toString('hex');
    const group = {id:'0-0@g.us',subject:'Lab',announce:false,creation:123,participants:[
        {id:'1@lid',admin:'admin'},{id:'2@c.us',admin:'superadmin'},{id:'3@lid'}
    ]};
    const list = {
        '/api/sessions/default':{name:'default',status:'WORKING'},
        '/api/sessions/default/me':{id:'1@lid'},
        '/api/default/groups':[group],
        '/api/default/groups/count':{count:1}
    };
    const state = {root,key,run,group,grant,elapsed:0,owned:true,calls:0,path:join(root,'f05-permit-'+run)};
    const read = async path => {
        assert.ok(Object.hasOwn(list,path));
        return structuredClone(list[path]);
    };
    const reference = 'test-sender-v1.' + (await observe(read,key))[0].binding;
    const text = 'Intelliman TEST · ' + run + '\nKia ora 🌿';
    const settings = {root,run,key,read,owned:async()=>state.owned,elapsed:()=>state.elapsed};
    state.settings = settings;
    state.reference = reference;
    state.issue = createConsent(settings);
    state.newIssuer = (changes={}) => createConsent({...settings,...changes});
    state.signal = AbortSignal.timeout(5000);
    state.open = (issuer=state.issue) => issuer('preview',{grant,run,reference},state.signal);
    state.confirm = (changes={},issuer=state.issue,signal=state.signal) =>
        issuer('authorize',{grant,run,text,ticket:state.preview.ticket,...changes},signal);
    state.send = async () => attempt({...settings,approval:await readConsent(root,run),submit:async payload=>{
        state.calls++;
        assert.equal(payload.text,text);
        return {key:{remoteJid:group.id,fromMe:true,id:'receipt'}};
    }},{jobId:run,text},state.signal);
    state.preview = await state.open();
    assert.equal(state.preview.stage,'preview');
    assert.deepEqual(Object.keys(state.preview).sort(),['created','name','size','stage','storage','ticket']);
    return state;
}

test('authorized record survives restart without the selection or login, permits one attempt only',async t=>{
    const s=await fixture(t);
    await assert.rejects(readConsent(s.root,s.run));
    assert.equal((await s.confirm()).stage,'authorized');
    assert.equal(s.calls,0);
    const saved = await readConsent(s.root,s.run);
    assert.deepEqual(Object.keys(saved).sort(),['at','audience','target']);
    for(const value of [s.key.toString('hex'),s.grant,s.preview.ticket,s.group.id,s.group.subject,s.run]){
        assert.ok(!JSON.stringify(saved).includes(value));
    }
    assert.equal((await s.open(s.newIssuer())).stage,'reserved');
    await assert.rejects(readConsent(s.root,s.run,()=>saved.at+1800000));
    await assert.rejects(readConsent(s.root,randomUUID()));
    await assert.rejects(readConsent(s.root,'../other'));
    assert.equal(await s.send(),true);
    assert.equal(await s.send(),false);
    assert.equal(s.calls,1);
});

test('wrong login, content, run, ticket, extra field and expired preview cannot grant authority', async t=>{
    const s=await fixture(t);
    for(const altered of [{grant:'0'.repeat(64)},{ticket:'0'.repeat(64)},{run:randomUUID()},{text:'different'},{address:s.group.id}]){
        s.preview=await s.open();
        assert.equal((await s.confirm(altered)).stage,'changed');
    }
    s.preview=await s.open();
    s.elapsed=120000;
    assert.equal((await s.confirm()).stage,'changed');
    assert.deepEqual(await fs.readdir(s.root),[]);
});

test('a changed audience, lost ownership or cancellation cannot issue a grant',async t=>{
    for (const fault of ['audience','admin','owner','cancel']) {
        const s=await fixture(t);
        if (fault==='audience') s.group.participants[2].id='4@lid';
        if (fault==='admin') s.group.participants[0].admin=null;
        if (fault==='owner') s.owned=false;
        const response=await s.confirm({},s.issue,fault==='cancel'?AbortSignal.abort():s.signal);
        assert.equal(response.stage,'changed');
        assert.deepEqual(await fs.readdir(s.root),[]);
    }
});

test('independent issuers cannot replace each other', async t=>{
    const s=await fixture(t);
    const peer=s.newIssuer();
    const {ticket}=await s.open(peer);
    const results=await Promise.all([s.confirm(),s.confirm({ticket},peer),s.confirm()]);
    assert.equal(results.filter(row=>row.stage==='authorized').length,1);
    assert.equal(await s.send(),true);
    assert.equal(s.calls,1);
});

test('an interrupted write stays reserved without an actionable grant',async t=>{
    const s=await fixture(t);
    const issuer=s.newIssuer({owned:async()=>{
        try { await fs.stat(join(s.path,'permit.json')); return false; }
        catch(error) { return error.code==='ENOENT'; }
    }});
    s.preview=await s.open(issuer);
    assert.equal((await s.confirm({},issuer)).stage,'reserved');
    assert.equal((await s.open()).stage,'reserved');
    await assert.rejects(readConsent(s.root,s.run));
    assert.equal(s.calls,0);
});

test('malformed and oversized approval records are unusable',async t=>{
    const s=await fixture(t);
    assert.equal((await s.confirm()).stage,'authorized');
    for(const contents of ['','x'.repeat(300),'{}','{"at":0,"audience":"","target":""}']){
        await fs.writeFile(join(s.path,'permit.json'),contents);
        await assert.rejects(readConsent(s.root,s.run));
    }
});

test('hosted roles check linked credentials, permit completion and fixed routes separately',async t=>{
    const s = await fixture(t);
    const consumer = createConsumer(consent,{attempt});
    assert.throws(()=>createQueueAccess('',approval,consent));
    const issuer = createQueueAccess(s.run,approval,consent);
    const worker = createQueueAccess(s.run,approval,consent,consumer);
    assert.deepEqual(issuer.routes,['/api/intelliman/queue-preview','/api/intelliman/queue-authorize']);
    assert.deepEqual(worker.routes,['/api/intelliman/direct']);
    assert.equal(await issuer.permitted(s.root),false);
    const folder = join(s.root,'noweb','default');
    await fs.mkdir(folder,{recursive:true});
    const file = join(folder,'creds.json');
    await fs.writeFile(file,'');
    assert.equal(await issuer.permitted(s.root),false);
    await fs.writeFile(file,'synthetic');
    assert.equal(await issuer.permitted(s.root),true);
    assert.equal(await worker.permitted(s.root),false);
    const issue = issuer.connect(s.settings);
    const run = s.run, grant = s.grant, text = approval.content(run);
    const command = {jobId:run,text};
    assert.equal(await issue('direct',command,s.signal),false);
    const {ticket} = await issue('queue-preview',{grant,run,reference:s.reference},s.signal);
    const body = {grant,run,ticket,text};
    assert.equal((await issue('queue-authorize',body,s.signal)).stage,'authorized');
    assert.equal(await worker.permitted(s.root),true);
    const dispatch = worker.connect({...s.settings,submit:async (path,payload,signal)=>{
        s.calls++;
        assert.equal(path,'/api/sendText');
        assert.equal(signal,s.signal);
        assert.deepEqual(payload,{session:'default',chatId:s.group.id,text,linkPreview:false});
        return {key:{fromMe:true,remoteJid:s.group.id,id:'receipt'}};
    }});
    assert.equal(await dispatch('queue-authorize',body,s.signal),false);
    assert.equal(await dispatch('direct',{...command,text:'other'},s.signal),false);
    s.group.participants[2].id='4@lid';
    assert.equal(await dispatch('direct',command,s.signal),false);
    assert.equal(s.calls,0);
    s.group.participants[2].id='3@lid';
    assert.equal(await dispatch('direct',command,s.signal),true);
    assert.equal(await dispatch('direct',command,s.signal),false);
    assert.equal(s.calls,1);
    await fs.rmdir(join(s.path,'ready'));
    assert.equal(await worker.permitted(s.root),false);
    assert.equal(await dispatch('direct',command,s.signal),false);
    await fs.unlink(file);
    assert.equal(await issuer.linked(s.root),false);
});
