// IM-112 (#18). One disposable worker process per cold start. There is no WAHA process.
'use strict';

const assert = require('node:assert/strict');
const { once } = require('node:events');
const fs = require('node:fs/promises');
const http = require('node:http');
const { ownership, configure, handler } = require('/lab/direct/guard.cjs');

assert.equal(process.env.DIRECT_ISOLATED, 'synthetic');
assert.equal(process.getuid(), 1654);
const cycle = process.argv[2];
assert.ok(['initial', 'resumed'].includes(cycle));
const folder = '/tmp/' + cycle + '/';
const root = '/tmp/synthetic-sender';
// Only the mount description is synthetic. Use the shipped file, claim and witness operations.
const claim = ownership(root, () => '1 2 3 / ' + root + ' rw - cifs synthetic rw', true);
const receipts = [];
let startup;
let started = false;
let ready = false;
let waiting = 0;
let statusReads = 0;

async function vendor(path, method = 'GET') {
    if (method === 'GET' && path === '/api/server/version') {
        return Response.json({ version: '2026.11.1', engine: 'NOWEB' });
    }
    if (method === 'GET' && path === '/api/sessions?all=true') {
        assert.equal(started, false);
        return Response.json([{ name: 'default', status: 'STOPPED', config: { noweb: { store: { enabled: false } } } }]);
    }
    if (method === 'POST' && path === '/api/sessions/default/start') {
        assert.equal(started, false);
        started = true;
        return Response.json({});
    }
    assert.equal(path, '/api/sessions/default');
    assert.equal(method, 'GET');
    assert.ok(started);
    return Response.json({ name: 'default', status: statusReads++ === 0 ? 'STARTING' : 'WORKING' });
}

async function boot() {
    await claim.acquire(false, () => true);
    assert.equal(claim.configured, true);
    const files = await fs.readdir(root + '/owner');
    assert.equal(files.length, 1);
    await fs.writeFile(folder + 'witness', files[0], { flag: 'wx' });
    await configure(claim, vendor, () => true);
    ready = true;
}

async function serve(req, res) {
    // Keep verification counts local even when callbacks overlap.
    let checks = 0;
    const handle = handler({
        secret: 'a'.repeat(64),
        worker: true,
        start() { startup ??= boot().catch(fail); },
        ready: () => ready,
        verify: async () => { await claim.verify(); checks++; },
        vendor: async (path, method, body) => {
            if (method === 'GET') return vendor(path, method);
            assert.ok(ready && started && statusReads > 1);
            assert.equal(method, 'POST');
            assert.equal(checks, 1);
            assert.ok(['/api/sendImage', '/api/sendText'].includes(path));
            assert.ok(['333@g.us', '444@g.us'].includes(body.chatId));
            receipts.push(body);
            return Response.json({ key: { id: 'synthetic', fromMe: true, remoteJid: body.chatId } });
        },
    });
    await handle(req, res);
    if (res.statusCode === 503) waiting++;
    if (req.method === 'POST') assert.equal(checks, 2);
}

const server = http.createServer((req, res) => serve(req, res).catch(fail));
async function run() {
    server.listen(3000, '127.0.0.1');
    await once(server, 'listening');
    const denied = await fetch('http://127.0.0.1:3000/api/server/version');
    assert.equal(denied.status, 403);
    assert.equal(startup, undefined);
    await fs.writeFile(folder + 'guard.up', '1', { flag: 'wx' });
    await once(process, 'SIGTERM');
    const closed = once(server, 'close');
    server.close();
    await closed;
    assert.ok(started && ready && waiting > 0);
    assert.equal(receipts.length, cycle === 'initial' ? 8 : 2);
    await claim.release();
    await fs.writeFile(folder + 'receipts.json', JSON.stringify(receipts), { flag: 'wx' });
}

function fail() {
    process.exit(1);
}

run().catch(fail);
