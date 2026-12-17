// IM-102 #8. Only disposable files and an in-memory transport.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {randomBytes} = require('node:crypto');
const fs = require('node:fs/promises');
const {join} = require('node:path');
const {tmpdir} = require('node:os');
const inventory = require('./sender-destinations.cjs');
const trial = require('./sender-trial.cjs');
const hex = () => randomBytes(32).toString('hex');

async function setup(t) {
    const root = await fs.mkdtemp(join(tmpdir(), 'im-f02-'));
    t.after(() => fs.rm(root, {recursive:true, force:true}));
    await fs.mkdir(join(root,'noweb/default'), {recursive:true});
    const file = join(root,'noweb/default/creds.json');
    await fs.writeFile(file, 'synthetic');
    const key = randomBytes(32);
    const group = {id:'0-0@g.us', subject:'Lab', announce:false, creation:123,
        participants:[{id:'1@c.us',admin:'admin'},{id:'2@lid',admin:'superadmin'},{id:'3@lid'}]};
    const state = {owned:true, time:100, grant:hex(), calls:[], group, file, root, stop:new AbortController()};
    const read = async path => {
        switch (path) {
            case '/api/sessions/default': return {name:'default',status:'WORKING'};
            case '/api/sessions/default/me': return {id:'1@c.us'};
            case '/api/default/groups': return [structuredClone(group)];
            case '/api/default/groups/count': return {count:1};
            default: throw Error();
        }
    };
    state.reference = 'test-sender-v1.' + (await inventory.observe(read,key))[0].binding;
    const options = {root,key,inventory,read,now:() => state.time,owned:async () => state.owned,
        submit:async (path,payload) => {
            state.calls.push({path,payload});
            if (state.action) return state.action(path);
            return {key:{fromMe:true,remoteJid:group.id,id:path}};
        }};
    state.newHost = () => trial.create(options);
    state.run = await state.newHost();
    const app = await fs.readFile(join(__dirname,'../../src/Intelliman.Server/Poc/DeliveryTrial.cs'), 'utf8');
    const field = name => JSON.parse(app.split('string ' + name + ' = ')[1].split(';')[0]);
    state.open = async (host=state.run) => host('preview',{grant:state.grant,reference:state.reference},state.stop.signal);
    state.post = (args={},host=state.run) => host('deliver',{ticket:state.preview.ticket,grant:state.grant,
        text:field('Text'),caption:field('Caption'),png:field('Png'), ...args},state.stop.signal);
    state.preview = await state.open();
    assert.equal(state.preview.stage,'preview');
    assert.deepEqual(Object.keys(state.preview).sort(),['created','name','size','stage','storage','ticket']);
    assert.equal(state.preview.storage,'present');
    assert.equal(state.calls.length,0);
    return state;
}

test('preview and two-receipt trial bind the exact published fixture once across a restart', async t => {
    const s = await setup(t);
    await fs.writeFile(s.file,'synthetic update');
    assert.deepEqual(await s.post(),{stage:'accepted',storage:'updated'});
    assert.deepEqual(s.calls.map(row=>row.path),['/api/sendText','/api/sendImage']);
    assert.equal(s.calls[0].payload.chatId,s.group.id);
    assert.equal(s.calls[0].payload.text,'Intelliman TEST · Sender A\nKia ora 🌿');
    assert.equal(s.calls[0].payload.linkPreview,false);
    assert.equal(s.calls[1].payload.caption,'Intelliman TEST · Tāmaki Makaurau 📷');
    assert.equal(s.calls[1].payload.chatId,s.group.id);
    assert.equal(s.calls[1].payload.file.mimetype,'image/png');
    assert.deepEqual(Buffer.from(s.calls[1].payload.file.data,'base64').subarray(1,4),Buffer.from('PNG'));
    assert.equal((await s.post()).stage,'reserved');
    assert.equal((await s.open(await s.newHost())).stage,'reserved');
    assert.equal(s.calls.length,2);
});

test('no caller content, changed login or stale preview can authorize a post', async t => {
    const s=await setup(t);
    for (const change of [{grant:hex()},{ticket:hex()},{caption:'other'},{text:'other'},{png:'other'},{url:'private'}]) {
        s.preview=await s.open();
        assert.equal((await s.post(change)).stage,'changed');
        assert.equal((await s.post()).stage,'changed');
    }
    s.preview=await s.open();
    s.time+=120000;
    assert.equal((await s.post()).stage,'changed');
    s.preview=await s.open();
    s.group.participants[2].id='44@lid';
    assert.equal((await s.post()).stage,'changed');
    s.group.subject='different';
    assert.equal((await s.open()).stage,'changed');
    assert.equal(s.calls.length,0);
});

test('membership or ownership loss between receipts stops the image', async t => {
    for (const change of ['admin','participant','owner','cancel']) {
        const s=await setup(t);
        s.action=()=>{
            if (change==='owner') s.owned=false;
            if (change==='cancel') s.stop.abort();
            if (change==='admin') s.group.participants[0].admin=null;
            if (change==='participant') s.group.participants[2].id='4@lid';
            return {key:{remoteJid:s.group.id,fromMe:true,id:'text'}};
        };
        assert.equal((await s.post()).stage,'text-only');
        assert.equal(s.calls.length,1);
    }
});

test('lost responses and unrelated receipts consume the reservation and never cause a replay', async t => {
    for (const change of ['throw','other','foreign','same','photo']) {
        const s=await setup(t);
        s.action=path=>{
            if (change==='throw' || (change==='photo' && path.endsWith('Image'))) throw Error('private-transport');
            return {key:{fromMe:change!=='foreign',remoteJid:change==='other'?'other':s.group.id,id:'same'}};
        };
        const second=['photo','same'].includes(change);
        assert.deepEqual(await s.post(),{stage:second?'image-uncertain':'text-uncertain',storage:'present'});
        assert.equal((await s.open(await s.newHost())).stage,'reserved');
        assert.equal(s.calls.length,second?2:1);
    }
});

test('hosts competing for the same path cannot submit twice',async t=>{
    const s=await setup(t);
    const peer=await s.newHost();
    const {ticket}=await s.open(peer);
    const results=await Promise.all([s.post(),s.post({ticket},peer),s.post()]);
    assert.equal(results.filter(x=>x.stage==='accepted').length,1);
    assert.equal(s.calls.length,2);
});

test('missing or empty credential file stops a trial before posting',async t=>{
    const s=await setup(t);
    await fs.writeFile(s.file,'');
    assert.deepEqual(await s.post(),{stage:'changed',storage:'unknown'});
    await assert.rejects(s.newHost());
    assert.equal(s.calls.length,0);
});
