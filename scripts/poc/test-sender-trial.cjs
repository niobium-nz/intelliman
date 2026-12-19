// IM-102 #8 and IM-106 #12. Only disposable files and an in-memory transport.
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

async function environment(t) {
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
    return {state, options};
}

async function setup(t) {
    const {state, options} = await environment(t);
    state.newHost = () => trial.create(options);
    state.run = await state.newHost();
    // Historical IM-102 fixture. Never take the retired content from the current TEST page.
    const original = {"text": "Intelliman TEST · Sender A\nKia ora 🌿", "caption": "Intelliman TEST · Tāmaki Makaurau 📷", "png": "iVBORw0KGgoAAAANSUhEUgAAAPAAAACQCAMAAAABfxb6AAAAD1BMVEUJLjn/++8mtZH/02/ydFeC9zWlAAABL0lEQVR42u3cSw7CMBBEQfO5/5lZAwmeKAjk6XoXsEpsIO4whiRJkqTTXZoGDAwMDAwMDAwM/Evw9WS3k91PBgwMDAwMDAwMDAwMDAwMDAwMDAx8DDxiwC9nNgdvHtsXvHtwU/CH/VBH8GQy1Q48HYk1Axdmca3ApSFgI/DWWRPx0uD9Y/bFK4M/rwx2xF3Ak0FCC/B0RbIpXhdcGc1siIFXAddWUe/iBuDilKoNuDoeWxw8DoMH8Jrg+iASGBgY+G/gI9vzZ7FPGBgYGNh3aWC/hz3x8EzLY9o0cNzNQ97dUt7tYdz9cN4CIG/jkbfiydtp5S3x8raWgWvavL104CI+8Z0Hr/EAAwMDAwMDAwMDAwMDAwMDAwN/B+wfxIGBgYGBgYGBgYHrYEmSJEnlHkNr3+uPGZwVAAAAAElFTkSuQmCC"};
    state.open = async (host=state.run) => host('preview',{grant:state.grant,reference:state.reference},state.stop.signal);
    state.post = (args={},host=state.run) => host('deliver',{ticket:state.preview.ticket,grant:state.grant,
        ...original, ...args},state.stop.signal);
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

// IM-106 #12. Simulate the released client's two requests behind the TEST supervisor.
async function clientLab(t) {
    const {state:s, options} = await environment(t);
    const adapter = require('./sender-adapter.cjs');
    const app = await fs.readFile(join(__dirname,'../../src/Intelliman.Server/Poc/DeliveryTrial.cs'), 'utf8');
    const value = name => JSON.parse(app.split('string ' + name + ' = ')[1].split(';')[0]);
    s.start = () => adapter.connect(options);
    s.run = s.start();
    s.call = (op, body) => s.run(op, body, s.stop.signal);
    s.open = () => s.call('adapter-preview', {grant:s.grant,reference:s.reference,previewMs:600000});
    s.preview = await s.open();
    assert.equal(s.preview.stage, 'preview');
    assert.equal(s.preview.group, undefined);
    s.consent = {grant:s.grant, ticket:s.preview.ticket, text:value('Text'), caption:value('Caption'), png:value('Png')};
    s.reserve = (change={}) => s.call('adapter-reserve', {...s.consent,...change});
    s.text = (change={}) => s.call('sendText', {chatId:s.group.id, session:'default', text:s.consent.text, linkPreview:false, ...change});
    s.image = (change={}) => s.call('sendImage', {chatId:s.group.id, session:'default', caption:s.consent.caption,
        file:{filename:'image.png',mimetype:'image/png',data:s.consent.png}, ...change});
    return s;
}

test('adapter checks the fixed client payloads and returns only the matching receipt keys', async t => {
    const s = await clientLab(t);
    assert.equal((await s.reserve()).group, s.group.id);
    assert.equal(s.calls.length, 0);
    s.action = path => ({key:{remoteJid:s.group.id,fromMe:true,id:path,extra:'private'},body:'private'});
    assert.deepEqual(await s.text(), {key:{remoteJid:s.group.id,fromMe:true,id:'/api/sendText'}});
    assert.deepEqual(await s.image(), {key:{remoteJid:s.group.id,fromMe:true,id:'/api/sendImage'}});
    assert.equal((await s.text()).stage, 'reserved');
    s.run = s.start();
    assert.equal((await s.open()).stage, 'reserved');
    assert.equal((await s.reserve()).stage, 'reserved');
    assert.equal(s.calls.length, 2);
});

test('adapter requires agreement on ten minutes and rejects old or caller-selected lifetimes', async t => {
    const s = await clientLab(t);
    const binding = {grant:s.grant, reference:s.reference};
    for (const extra of [{}, {previewMs:120000}, {previewMs:600001}, {previewMs:'600000'}, {previewMs:600000, extra:1}]) {
        assert.equal((await s.call('adapter-preview', {...binding,...extra})).stage, 'changed');
    }
    assert.equal((await s.reserve()).stage, 'changed');
    assert.equal(s.calls.length, 0);
});

test('adapter preserves one fixed deadline from preview through both typed submissions', async t => {
    const s = await clientLab(t);
    s.time += 599999;
    assert.equal((await s.reserve()).stage, 'prepared');
    assert.ok((await s.text()).key);
    s.time++;
    assert.equal((await s.image()).stage, 'changed');
    assert.equal(s.calls.length, 1);
    assert.equal((await s.open()).stage, 'reserved');
});

test('adapter rejects missing credentials, expired previews and mismatched consents', async t => {
    const adapter = require('./sender-adapter.cjs');
    const s = await clientLab(t);
    assert.ok(await adapter.permitted(s.root));
    for (const patch of [{ticket:hex()}, {grant:hex()}, {text:'different'}, {png:'other'}, {caption:'other'}, {extra:true}]) {
        s.consent.ticket = (await s.open()).ticket;
        assert.equal((await s.reserve(patch)).stage, 'changed');
        assert.equal((await s.reserve()).stage, 'changed');
    }
    s.consent.ticket = (await s.open()).ticket;
    s.time += 600000;
    assert.equal((await s.reserve()).stage,'changed');
    s.consent.ticket = (await s.open()).ticket;
    s.group.participants.push({id:'7@lid'});
    assert.equal((await s.reserve()).stage, 'changed');
    await fs.unlink(s.file);
    assert.equal(await adapter.permitted(s.root), false);
    assert.equal((await s.open()).stage, 'changed');
    assert.equal(s.calls.length, 0);
});

test('adapter checks the group and reservation before each vendor call', async t => {
    for (const change of ['audience','deadline','ownership','file','cancelled','payload','url','order']) {
        const s = await clientLab(t);
        assert.equal((await s.reserve()).stage, 'prepared');
        if (change === 'order') {
            assert.equal((await s.image()).stage,'reserved');
            assert.equal((await s.text()).stage,'reserved');
            assert.equal(s.calls.length,0);
            continue;
        }
        assert.ok((await s.text()).key);
        const patch = {};
        if (change === 'audience') s.group.participants.pop();
        if (change === 'deadline') s.time += 600000;
        if (change === 'ownership') s.owned = false;
        if (change === 'file') await fs.unlink(s.file);
        if (change === 'cancelled') s.stop.abort();
        if (change === 'payload') patch.caption = 'caller caption';
        if (change === 'url') patch.file = {url:'https://example.invalid'};
        assert.equal((await s.image(patch)).stage,'changed');
        assert.equal((await s.image()).key,undefined);
        assert.equal(s.calls.length,1);
    }
});

test('no second submission after a lost or conflicting text receipt', async t => {
    for (const action of [()=>{throw Error();}, ()=>({key:{remoteJid:'9@g.us',fromMe:true,id:'other'}})]) {
        const s = await clientLab(t);
        await s.reserve();
        s.action = action;
        assert.equal((await s.text()).key,undefined);
        assert.equal((await s.text()).key,undefined);
        assert.equal((await s.image()).key,undefined);
        assert.equal(s.calls.length,1);
    }
});

test('only one adapter caller can claim the preview or submit either payload', async t => {
    const s = await clientLab(t);
    const pair = f => Promise.all([f(),f()]);
    assert.equal((await pair(s.reserve)).filter(row=>row.stage==='prepared').length,1);
    assert.equal((await pair(s.text)).filter(row=>row.key).length,1);
    assert.equal((await pair(s.image)).filter(row=>row.key).length,1);
    assert.equal(s.calls.length,2);
});

test('typed sender calls cannot change the recipient, session or approved content', async t => {
    for (const patch of [{chatId:'9@g.us'}, {session:'other'}, {linkPreview:true}, {text:'different'}, {mentions:['all']}]) {
        const s = await clientLab(t);
        assert.equal((await s.reserve()).stage,'prepared');
        assert.equal((await s.text(patch)).key,undefined);
        assert.equal((await s.text()).key,undefined);
        assert.equal(s.calls.length,0);
    }
});

test('adapter rejects a repeated image receipt and never releases the reservation', async t => {
    const s = await clientLab(t);
    assert.equal((await s.reserve()).stage, 'prepared');
    s.action = () => ({key:{remoteJid:s.group.id,fromMe:true,id:'same-key'}});
    assert.equal((await s.text()).key.id, 'same-key');
    assert.equal((await s.image()).key, undefined);
    assert.equal((await s.image()).stage, 'reserved');
    s.run = s.start();
    assert.equal((await s.open()).stage, 'reserved');
    assert.equal(s.calls.length, 2);
});
