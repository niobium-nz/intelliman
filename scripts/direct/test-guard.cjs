'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {Readable} = require('node:stream');
const {EventEmitter} = require('node:events');
const fs = require('node:fs/promises');
const {mkdirSync} = require('node:fs');
const {tmpdir} = require('node:os');
const {join} = require('node:path');
const {ownership, handler, configure, validate} = require('./guard.cjs');

async function fixture(t) {
    const root = await fs.mkdtemp(join(tmpdir(), 'guard-test-'));
    t.after(() => fs.rm(root, {recursive: true, force: true}));
    const mounts = async () => '1 2 3 / ' + root + ' rw - cifs synthetic rw\n';
    return {root, fresh: (worker = false) => ownership(root, mounts, worker)};
}

test('requires a mounted share and an existing session unless bootstrapping', async t => {
    const {root, fresh} = await fixture(t);
    await assert.rejects(ownership(root, async () => '').acquire(true, () => true));
    assert.deepEqual(await fs.readdir(root), []);
    await assert.rejects(fresh().acquire(false, () => true));
    assert.deepEqual(await fs.readdir(root), ['owner']);
});

test('first pairing never claims a populated, interrupted or worker share', async t => {
    const {root, fresh} = await fixture(t);
    const active = () => true;
    await assert.rejects(fresh(true).acquire(true, active));
    assert.deepEqual(await fs.readdir(root), []);
    const sentinel = join(root, 'unrelated');
    await fs.writeFile(sentinel, 'unchanged');
    await assert.rejects(fresh().acquire(true, active));
    assert.deepEqual(await fs.readdir(root), ['unrelated']);
    assert.equal(await fs.readFile(sentinel, 'utf8'), 'unchanged');
    await fs.unlink(sentinel);

    const first = fresh();
    await first.acquire(true, active);
    await first.release();
    // A clean shutdown after the claim but before setup is still an earlier attempt.
    await assert.rejects(fresh().acquire(true, active));
    const session = join(first.directory, 'default');
    await fs.mkdir(session);
    await fs.writeFile(join(session, '.waha.session.config.json'), '{}');
    await fs.writeFile(join(session, 'creds.json'), 'unchanged');
    await assert.rejects(fresh().acquire(true, active));
    assert.deepEqual(await fs.readdir(root), ['noweb']);
    assert.equal(await fs.readFile(join(session, 'creds.json'), 'utf8'), 'unchanged');
    const existing = fresh();
    await existing.acquire(false, active);
    assert.equal(existing.configured, true);
    await existing.release();
});

test('an interrupted first claim cannot cross a newly occupied share', async t => {
    const {root, fresh} = await fixture(t);
    // Simulate pre-existing session state arriving after the initial inventory.
    await assert.rejects(fresh().acquire(true, () => {
        mkdirSync(join(root, 'noweb'));
        return true;
    }));
    assert.deepEqual(await fs.readdir(join(root, 'noweb')), []);
    assert.ok((await fs.lstat(join(root, 'owner'))).isDirectory());
});

test('excludes a concurrent owner and retains the claim on lost ownership', async t => {
    const {root, fresh} = await fixture(t);
    const first = fresh();
    await first.acquire(true, () => true);
    let checks = 0;
    await assert.rejects(fresh().acquire(false, () => ++checks === 1));
    assert.equal(checks, 2);
    await first.verify();
    const path = join(root, 'owner');
    const [file] = await fs.readdir(path);
    await fs.writeFile(join(path, file), 'another-owner');
    await assert.rejects(first.verify());
    await assert.rejects(first.release());
    assert.deepEqual(await fs.readdir(path), [file]);
});

test('every worker verification requires the same regular nonempty credential file to remain available', async t => {
    const {root, fresh} = await fixture(t);
    const folder = join(root, 'noweb', 'default');
    await fs.mkdir(folder, {recursive: true});
    await fs.writeFile(join(folder, '.waha.session.config.json'), '{}');
    const file = join(folder, 'creds.json');
    await fs.writeFile(file, 'synthetic');
    const worker = fresh(true);
    await worker.acquire(false, () => true);
    await worker.verify();
    await fs.truncate(file);
    await assert.rejects(worker.verify());
    await fs.unlink(file);
    await assert.rejects(worker.verify());
    await fs.symlink(join(folder, '.waha.session.config.json'), file);
    await assert.rejects(worker.release());
    assert.ok((await fs.lstat(join(root, 'owner'))).isDirectory());
});

test('a partial session during child startup stops creation even if the vendor sees no sessions', async t => {
    const {root, fresh} = await fixture(t);
    const claim = fresh();
    const active = () => true;
    await claim.acquire(true, active);
    const session = join(claim.directory, 'default');
    const writes = [];
    const vendor = async (path, method) => {
        if (path === '/api/server/version') return Response.json({version: '2026.11.1', engine: 'NOWEB'});
        if (path === '/api/sessions?all=true') {
            await fs.mkdir(session);
            await fs.writeFile(join(session, 'creds.json'), 'unexpected');
            return Response.json([]);
        }
        if (method === 'POST') writes.push(path);
        return Response.json({status: 'STOPPED'});
    };
    await assert.rejects(configure(claim, vendor, active));
    assert.deepEqual(writes, []);
    assert.equal(await fs.readFile(join(session, 'creds.json'), 'utf8'), 'unexpected');
    await assert.rejects(claim.release());
    assert.ok((await fs.lstat(join(root, 'owner'))).isDirectory());
});

test('creates only on empty explicit bootstrap and restores the same stopped session', async t => {
    const {fresh} = await fixture(t);
    const initial = fresh();
    const active = () => true;
    await initial.acquire(true, active);
    let sessions = [];
    const writes = [];
    const vendor = async (path, method, data) => {
        if (path === '/api/server/version') return Response.json({version: '2026.11.1', engine: 'NOWEB'});
        if (path === '/api/sessions?all=true') return Response.json(sessions);
        assert.equal(method, 'POST');
        writes.push(path);
        if (path === '/api/sessions') {
            await fs.mkdir(join(initial.directory, 'default'));
            await fs.writeFile(join(initial.directory, 'default', '.waha.session.config.json'), '{}');
            sessions = [{name: data.name, status: 'STOPPED', config: data.config}];
            return Response.json(sessions[0]);
        }
        assert.equal(path, '/api/sessions/default/start');
        return Response.json({});
    };
    await configure(initial, vendor, active);
    await initial.release();
    const restored = fresh();
    await restored.acquire(false, active);
    await configure(restored, vendor, active);
    assert.deepEqual(writes, ['/api/sessions', '/api/sessions/default/start', '/api/sessions/default/start']);
    sessions[0].config.noweb.store.enabled = true;
    await assert.rejects(configure(restored, vendor, active));
    assert.equal(writes.length, 3);
    await restored.release();
});

const secret = 'a'.repeat(64);
const text = {session: 'default', chatId: '111@g.us', text: 'synthetic 🌿', linkPreview: false};
const image = {session: 'default', chatId: '111@g.us', caption: text.text,
    file: {mimetype: 'image/jpeg', filename: 'image.jpg', data: Buffer.from([255, 216, 255, 1]).toString('base64')}};

function runtime(options = {}) {
    const sends = [];
    let checks = 0;
    const handle = handler({secret, worker: true, start: () => {}, ready: () => true, verify: async () => { checks++; },
        vendor: async (path, method, data) => {
            if (path === '/api/sessions/default') {
                return Response.json({name: 'default', status: options.status || 'WORKING', private: 'omit'});
            }
            if (path === '/api/server/version') return Response.json({engine: 'NOWEB', version: '2026.11.1', private: 'omit'});
            if (path === '/api/default/auth/qr') return new Response('synthetic', {headers: {'Content-Type': 'image/png'}});
            assert.equal(method, 'POST');
            sends.push({path, data});
            if (options.fail) throw Error();
            return Response.json({key: {remoteJid: data.chatId, id: 'synthetic', fromMe: true}, private: 'omit'});
        }, ...options});
    const call = async (url, data, key = secret) => {
        const req = Readable.from(data ? [JSON.stringify(data)] : []);
        Object.assign(req, {url, method: data ? 'POST' : 'GET', headers: {'x-api-key': key, 'content-type': 'application/json'}});
        const res = new EventEmitter();
        res.writeHead = (code, headers) => Object.assign(res, {code, headers});
        res.end = body => { res.body = body; };
        await handle(req, res);
        return res;
    };
    return {sends, call, checks: () => checks};
}

test('operator cannot submit, expose vendor administration or bypass authorization', async () => {
    const operator = runtime({worker: false, status: 'SCAN_QR_CODE'});
    assert.equal((await operator.call('/api/sendText', text)).code, 403);
    assert.equal((await operator.call('/api/sessions', text)).code, 403);
    assert.equal((await operator.call('/api/sessions/default', null, 'b'.repeat(64))).code, 403);
    assert.equal((await operator.call('/api/sessions/default?extra=1')).code, 403);
    assert.equal(operator.checks(), 0);
    const qr = await operator.call('/api/default/auth/qr');
    assert.equal(qr.headers['Content-Type'], 'image/png');
    assert.equal(qr.headers['Cache-Control'], 'no-store');
    assert.equal(operator.sends.length, 0);
});

test('only an owned, working instance can submit validated original content', async () => {
    const app = runtime();
    for (const path of ['/api/sessions/default', '/api/server/version']) {
        const info = await app.call(path);
        assert.equal(info.code, 200);
        assert.equal(info.headers['X-Intelliman-Guard'], 'owned-v1');
        assert.ok(!info.body.includes('private'));
    }
    await assert.rejects(app.call('/api/default/auth/qr'));
    for (const [path, payload] of [['/api/sendText', text], ['/api/sendImage', image]]) {
        const res = await app.call(path, payload);
        assert.equal(res.code, 200);
        assert.ok(!res.body.includes('private'));
        assert.deepEqual(app.sends.at(-1), {path, data: payload});
    }
    assert.equal(app.checks(), 6);
    assert.equal(app.sends.length, 2);
});

test('unavailable, unlinked, lost and uncertain states never produce a successful response', async () => {
    assert.equal((await runtime({ready: () => false}).call('/api/sessions/default')).code, 503);
    for (const options of [{status: 'SCAN_QR_CODE'}, {verify: async () => { throw Error(); }}, {fail: true}]) {
        const app = runtime(options);
        await assert.rejects(app.call('/api/sendText', text));
        assert.equal(app.sends.length, options.fail ? 1 : 0);
    }
});

test('direct path rejects individual, remote media, unexpected field and invalid image payloads', () => {
    assert.throws(() => validate('/api/sendText', {...text, chatId: '111@c.us'}));
    assert.throws(() => validate('/api/sendText', {...text, linkPreview: true}));
    assert.throws(() => validate('/api/sendImage', {...image, file: {...image.file, url: 'https://example.invalid'}}));
    assert.throws(() => validate('/api/sendImage', {...image, file: {...image.file, data: 'invalid'}}));
    assert.throws(() => validate('/api/sendImage', {...image, session: 'other'}));
});

test('legacy inventory is scoped, read-only and never starts the original sender', async () => {
    const route = '/api/intelliman/legacy-catalog-inventory';
    const calls = [];
    let starts = 0, changed = false, n = 0, ready = true;
    const options = {worker: false, legacyCatalog: true, start: () => { starts++; }, ready: () => ready,
        vendor: async (path, method) => {
            assert.equal(method, 'GET');
            calls.push(path);
            if (path === '/api/sessions/default') return Response.json({name: 'default', status: 'WORKING'});
            if (path === '/api/sessions/default/me') {
                return Response.json({id: changed && ++n === 2 ? '55@c.us' : '44@c.us', displayName: 'not returned'});
            }
            if (path === '/api/default/groups') return Response.json({'111@g.us': {id: '111@g.us'}});
            assert.equal(path, '/api/default/groups/count');
            return Response.json({count: 1});
        }};
    const app = runtime(options);
    assert.equal((await runtime({...options, worker: true}).call(route)).code, 403);
    assert.equal((await runtime({...options, legacyCatalog: false}).call(route)).code, 403);
    assert.equal((await app.call(route, null, 'f'.repeat(64))).code, 403);
    ready = false;
    assert.equal((await app.call(route)).code, 503);
    assert.deepEqual(calls, []);
    assert.equal(starts, 0);
    ready = true;
    const response = await app.call(route);
    assert.equal(response.code, 200);
    assert.deepEqual(JSON.parse(response.body), {account: {id: '44@c.us', lid: null},
        groups: {'111@g.us': {id: '111@g.us'}}, count: {count: 1}});
    assert.ok(calls.every(path => !path.includes('send') && !path.includes('messages')));
    assert.equal(starts, 0);
    changed = true;
    await assert.rejects(app.call(route));
    assert.equal(starts, 0);
});
