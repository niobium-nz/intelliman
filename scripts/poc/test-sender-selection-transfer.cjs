// Synthetic only: no service login, accounts, provider writes or secret installation.
'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {join} = require('node:path');
const {tmpdir} = require('node:os');
const {fixture} = require('../direct/rehearse-selection.cjs');
const {operator} = require('../direct/selection.cjs');
const transfer = require('./sender-selection-transfer.cjs');

async function setup(t) {
    const root = await fs.mkdtemp(join(tmpdir(), 'im-selection-'));
    t.after(() => fs.rm(root, {recursive:true, force:true}));
    const folder = join(root, 'noweb/default');
    await fs.mkdir(folder, {recursive:true});
    const credentials = join(folder, 'creds.json');
    await fs.writeFile(credentials, 'disposable fixture', {mode:0o600});
    const {file, group, host, grant, data} = await fixture();
    const actual = [];
    const reads = [];
    const control = operator(file, 'original-test', raw => { actual.push(JSON.parse(raw)); return true; });
    let owns = true;
    let ticks = 0;
    const op = transfer.connect({...host, root, owned:() => owns,
        now:() => ({wall:1000000+ticks,monotonic:ticks}),
        read:async (path, signal) => { signal.throwIfAborted(); reads.push(path); return host.read(path); },
        submit:() => { throw Error('No provider writes allowed.'); }});
    const {signal} = new AbortController();
    return {actual, control, op, group, grant, data, signal, reads, credentials,
        lose:() => {owns=false;}, advance:() => {ticks+=600001;}};
}

test('approved original selection crosses the loopback adapter once and remains encrypted', async t => {
    const s = await setup(t);
    assert.deepEqual(transfer.routes, ['/api/intelliman/selection-preview','/api/intelliman/selection-release']);
    const view = await s.op('selection-preview',{grant:s.grant,...s.control.request},s.signal);
    assert.deepEqual(s.control.compare(view), {name:s.group.subject,size:s.group.participants.length,created:s.group.creation});
    assert.equal(JSON.stringify(view).includes(s.group.id),false);
    const body={grant:s.grant,...s.control.decide(true)};
    const reply=await s.op('selection-release',body,s.signal);
    assert.deepEqual(Object.keys(reply),['sealed']);
    assert.equal(JSON.stringify(reply).includes(s.group.id),false);
    await s.control.consume(reply.sealed);
    assert.deepEqual(s.actual,[{'original-test':s.group.id}]);
    await assert.rejects(s.op('selection-release',body,s.signal),/TEST selection unavailable/);
    assert.ok(s.reads.every(path => path.startsWith('/api/')));
});

test('a different operator, changed audience, or arbitrary operation cannot produce a handoff', async t => {
    const s = await setup(t);
    await assert.rejects(s.op('sendText',{grant:s.grant},s.signal));
    await assert.rejects(s.op('selection-preview',{grant:s.grant,...s.control.request,group:s.group.id},s.signal));
    const view=await s.op('selection-preview',{grant:s.grant,...s.control.request},s.signal);
    s.control.compare(view);
    const body={grant:s.grant,...s.control.decide(true)};
    await assert.rejects(s.op('selection-release',{...body,grant:'f'.repeat(64)},s.signal));
    s.data['/api/default/groups'][0].participants[3].id='204@lid';
    await assert.rejects(s.op('selection-release',body,s.signal));
    assert.deepEqual(s.actual,[]);
});

test('missing linked credentials, ownership loss, or expiry stop the transfer', async t => {
    for (const action of ['drop','lose','advance']) {
        const s=await setup(t);
        s.control.compare(await s.op('selection-preview',{grant:s.grant,...s.control.request},s.signal));
        if (action==='drop') await fs.unlink(s.credentials); else s[action]();
        await assert.rejects(s.op('selection-release',{grant:s.grant,...s.control.decide(true)},s.signal));
        assert.deepEqual(s.actual,[]);
    }
});
