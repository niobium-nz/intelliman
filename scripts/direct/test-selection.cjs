'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {operator, sender} = require('./selection.cjs');
const {fixture, rehearse} = require('./rehearse-selection.cjs');

const failure = {message:'TEST selection unavailable.'};
const wire = value => JSON.parse(JSON.stringify(value));
const duration = 600000;
const other = '0'.repeat(64);

async function setup(sink, initial = {}) {
    const {file, group, data, grant, host} = await fixture();
    const controller = new AbortController();
    const {signal} = controller;
    const paths = [];
    const writes = [];
    const diagnoses = [];
    const control = {authorized:true, owned:true, time:0, ...initial};
    const now = () => ({wall:control.wall ?? control.time, monotonic:control.monotonic ?? control.time});
    const service = sender({...host, now, authorized:g => control.authorized && host.authorized(g),
        diagnose:(op, stage) => diagnoses.push([op, stage]),
        owned:() => control.owned, read:async (path, s) => {
            assert.equal(s, signal);
            paths.push(path);
            control.onRead?.(paths.length);
            return host.read(path);
        }});
    const mac = operator(file, 'group-a', value => {
        writes.push(value);
        return sink ? sink(value) : true;
    }, now);
    const preview = (request = mac.request, g = grant) => service.preview(g, wire(request), signal);
    const release = (decision, g = grant) => service.release(g, wire(decision), signal);
    const decision = async () => {
        mac.compare(wire(await preview()));
        return mac.decide(true);
    };
    return {control, controller, file, group, data, grant, paths, writes, diagnoses, mac, preview, release, decision};
}

test('one original selection yields one private map after three complete read-only inventories', async () => {
    const {file, group, data, grant, paths, writes, mac, preview, release, control} = await setup();
    const row = await preview();
    const view = mac.compare(wire(row));
    assert.deepEqual(view, {name:group.subject, size:4, created:group.creation});
    control.time = duration - 1;
    const decision = mac.decide(true);
    assert.throws(() => mac.decide(true), failure);
    assert.deepEqual(writes, []);
    const sealed = await release(decision);
    const transcript = JSON.stringify([mac.request, row, decision, sealed]);
    for (const hidden of [file.toString().trim().split('.')[1], grant, group.id, 'stamp', 'participants', '@lid'])
        assert.ok(!transcript.includes(hidden));
    assert.deepEqual(Object.keys(mac.request).sort(), ['locator', 'recipient']);
    assert.deepEqual(Object.keys(row).sort(), ['created', 'name', 'size', 'tag', 'ticket']);
    await mac.consume(sealed);
    assert.deepEqual(writes, [JSON.stringify({'group-a':group.id})]);
    await assert.rejects(mac.consume(sealed), failure);
    await assert.rejects(release(decision), failure);
    await assert.rejects(preview(), failure);
    const pass = [...Object.keys(data), ...Object.keys(data).slice(0, 2)];
    assert.deepEqual(paths, [...pass, ...pass, ...pass]);
});

test('reject non-buffer input, bad bytes, invalid aliases and extra fields', async () => {
    const {file, mac, preview, paths} = await setup();
    for (const bad of [file.toString(), file.subarray(1), Buffer.concat([Buffer.from([160]), file]),
        Buffer.concat([file, Buffer.from('    ')]), Buffer.from(file.toString().toUpperCase())])
        assert.throws(() => operator(bad, 'ok', () => true), failure);
    for (const alias of ['a__b', 'a/b', 'a.b', '', 'a'.repeat(65)])
        assert.throws(() => operator(file, alias, () => true), failure);
    await assert.rejects(preview({...mac.request, extra:true}), failure);
    assert.equal(paths.length, 0);
});

test('no match after substitution of the recipient key or a different selection', async () => {
    const a = await setup();
    const b = await setup();
    await assert.rejects(a.preview({...a.mac.request, recipient:b.mac.request.recipient}), failure);
    await assert.rejects(b.preview(a.mac.request), failure);
    assert.equal(a.paths.length, 6);
    assert.equal(b.paths.length, 6);
});

test('diagnostics distinguish unavailable inventory from a changed saved selection without including input', async () => {
    const offline = await setup(undefined, {onRead:() => {throw Error('private fixture content');}});
    await assert.rejects(offline.preview(), failure);
    assert.deepEqual(offline.diagnoses, [['preview', 'linked-inventory']]);
    const unmatched = await setup();
    await assert.rejects(unmatched.preview({...unmatched.mac.request, locator:other}), failure);
    assert.deepEqual(unmatched.diagnoses, [['preview', 'saved-selection-match']]);
    assert.deepEqual(offline.writes.concat(unmatched.writes), []);
});

test('a private comparison cannot move between previews or change the displayed fields', async () => {
    const a = await setup();
    const b = await setup();
    const row = await a.preview();
    assert.throws(() => b.mac.compare(row), failure);
    assert.throws(() => a.mac.compare({...row, size:5}), failure);
    assert.throws(() => a.mac.compare(row), failure);
    assert.throws(() => a.mac.decide(true), failure);
});

test('only an explicit confirmation after comparison can proceed', async () => {
    for (const response of [false, undefined, 'yes']) {
        const {mac, preview} = await setup();
        assert.throws(() => mac.decide(true), failure);
        mac.compare(await preview());
        assert.throws(() => mac.decide(response), failure);
        assert.throws(() => mac.decide(true), failure);
    }
});

test('authorization and ownership are required throughout the read sequence', async () => {
    for (const field of ['authorized','owned']) {
        const f = await setup();
        f.control.onRead = () => { f.control[field] = false; };
        await assert.rejects(f.preview(), failure);
        assert.equal(f.paths.length, 1);
        await assert.rejects(f.preview(), failure);
    }
    const f = await setup();
    await assert.rejects(f.preview(f.mac.request, other), failure);
    assert.equal(f.paths.length, 0);
});

test('a different grant, ticket or approval consumes the transfer without another inventory', async () => {
    for (const field of ['ticket','approval','grant']) {
        const f = await setup();
        const decision = await f.decision();
        if (field === 'grant') await assert.rejects(f.release(decision, other), failure);
        else await assert.rejects(f.release({...decision, [field]:other}), failure);
        await assert.rejects(f.release(decision), failure);
        assert.equal(f.paths.length, 12);
    }
});

test('cancellation, revoked access and lost ownership suppress even the final result', async () => {
    for (const field of ['abort','authorized','owned']) {
        const f = await setup();
        const decision = await f.decision();
        f.control.onRead = n => {
            if (n === 18) {
                if (field === 'abort') f.controller.abort(Error('private detail'));
                else f.control[field] = false;
            }
        };
        await assert.rejects(f.release(decision), failure);
        assert.equal(f.paths.length, 18);
        await assert.rejects(f.release(decision), failure);
    }
});

test('expiry is checked at comparison, confirmation, final read and consumption', async () => {
    for (const stage of ['compare', 'decide', 'read', 'consume']) {
        const f = await setup();
        const row = await f.preview();
        const expire = () => { f.control.time = duration; };
        if (stage === 'compare') {
            expire();
            assert.throws(() => f.mac.compare(row), failure);
        } else {
            f.mac.compare(row);
            if (stage === 'decide') {
                expire();
                assert.throws(() => f.mac.decide(true), failure);
            } else if (stage === 'read') {
                f.control.onRead = n => { if (n === 18) expire(); };
                await assert.rejects(f.release(f.mac.decide(true)), failure);
            } else {
                const sealed = await f.release(f.mac.decide(true));
                expire();
                await assert.rejects(f.mac.consume(sealed), failure);
            }
        }
        assert.deepEqual(f.writes, []);
    }
});

test('wall-clock correction, sleep and independent monotonic expiry cannot extend a preview', async () => {
    const a = await setup(undefined, {wall:1200000});
    const row = await a.preview();
    a.control.wall = 600000;
    a.control.monotonic = duration;
    assert.throws(() => a.mac.compare(row), failure);

    const b = await setup(undefined, {wall:1200000});
    b.mac.compare(await b.preview());
    b.control.wall = 1200001;
    b.control.monotonic = duration;
    assert.throws(() => b.mac.decide(true), failure);

    const c = await setup();
    const decision = await c.decision();
    c.control.wall = duration;
    await assert.rejects(c.release(decision), failure);
    assert.equal(c.paths.length, 12);

    const d = await setup(undefined, {wall:1200000});
    const sealed = await d.release(await d.decision());
    d.control.wall = 1199999;
    assert.throws(() => operator(d.file, 'test', () => true, () => ({wall:NaN, monotonic:0})), failure);
    await assert.rejects(d.mac.consume(sealed), failure);
    assert.deepEqual(d.writes, []);
});

test('a clock moving backwards during recheck or a nonfinite reading fails closed', async () => {
    for (const value of [0, Infinity, NaN]) {
        const f = await setup();
        const decision = await f.decision();
        f.control.monotonic = 100;
        f.control.onRead = () => { f.control.monotonic = value; };
        await assert.rejects(f.release(decision), failure);
        assert.equal(f.paths.length, 13);
        await assert.rejects(f.release(decision), failure);
    }
});

test('recheck all members, creation date, posting rights, admins, session and ambiguous groups', async () => {
    for (const change of [
        g => { g.participants[3].id = '301@lid'; },
        g => { g.creation++; },
        g => { g.announce = true; },
        g => { g.participants[1].admin = null; },
        (g, d) => { d['/api/sessions/default'].status = 'SCAN_QR_CODE'; },
        (g, d) => { d['/api/sessions/default/me'].id = '102@c.us'; },
        (g, d) => {
            d['/api/default/groups'].push({...g, id:'999@g.us'});
            d['/api/default/groups/count'].count++;
        }
    ]) {
        const f = await setup();
        const decision = await f.decision();
        change(f.group, f.data);
        await assert.rejects(f.release(decision), failure);
        await assert.rejects(f.release(decision), failure);
        assert.deepEqual(f.writes, []);
    }
});

test('the initial read has its own deadline and cannot arm an interrupted transfer', async () => {
    const a = await setup();
    a.control.onRead = () => { a.control.time = duration; };
    await assert.rejects(a.preview(), failure);
    const b = await setup();
    const pending = b.preview();
    await assert.rejects(b.release({approval:other, ticket:other}), failure);
    await assert.rejects(pending, failure);
    const c = await setup();
    c.control.onRead = n => { if (n === 12) c.control.time = 5000; };
    const decision = await c.decision();
    c.control.time += duration - 1;
    await c.mac.consume(await c.release(decision));
    assert.equal(c.writes.length, 1);
});

test('competing release attempts cannot both return a result', async () => {
    const f = await setup();
    const d = await f.decision();
    const results = await Promise.allSettled([f.release(d), f.release(d)]);
    assert.deepEqual(results.map(r => r.status), ['fulfilled', 'rejected']);
    assert.equal(f.paths.length, 18);
});

test('corrupted and swapped results close the Mac without passing anything to the sink', async () => {
    const a = await setup();
    const b = await setup();
    const sealed = await a.release(await a.decision());
    await b.decision();
    await assert.rejects(b.mac.consume(sealed), failure);
    await assert.rejects(a.mac.consume('A'.repeat(512)), failure);
    await assert.rejects(a.mac.consume(sealed), failure);
    assert.deepEqual([...a.writes, ...b.writes], []);
});

test('a failed or uncertain sink never exposes its error or gets a second invocation', async () => {
    for (const sink of [() => false, async value => { throw Error(value); }]) {
        const f = await setup(sink);
        const sealed = await f.release(await f.decision());
        await assert.rejects(f.mac.consume(sealed), failure);
        await assert.rejects(f.mac.consume(sealed), failure);
        assert.equal(f.writes.length, 1);
    }
});

test('offline rehearsal fixes the repository, environment and no-store and uses only stdin', async () => {
    let calls = 0;
    await rehearse((exe, args, options) => {
        calls++;
        assert.equal(exe, 'gh');
        assert.deepEqual(args, ['secret','set','DIRECT_DESTINATION_GROUPS','--repo','niobium-nz/intelliman',
            '--env','test','--no-store']);
        assert.equal(options.env.GH_HOST, 'github.com');
        assert.equal(options.env.GH_PROMPT_DISABLED, '1');
        assert.deepEqual(options.stdio, ['pipe','pipe','pipe']);
        assert.equal(options.input, '{"test-group":"123-456@g.us"}');
        return {status:0, stdout:Buffer.alloc(Buffer.byteLength(options.input) + 48).toString('base64') + '\n'};
    });
    assert.equal(calls, 1);
    for (const result of [{status:1, stderr:'private'}, {status:0, stdout:'bad'}, {status:null, signal:'SIGTERM'}])
        await assert.rejects(rehearse(() => result), failure);
});
