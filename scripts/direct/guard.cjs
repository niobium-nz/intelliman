// IM-110. Exclusive Azure Files ownership for the pinned NOWEB runtime.
'use strict';
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {randomBytes, randomUUID, timingSafeEqual} = require('node:crypto');
const {once} = require('node:events');
const fs = require('node:fs/promises');
const {createServer} = require('node:http');
const {setTimeout: sleep} = require('node:timers/promises');
const senderWebVersion = require('../poc/sender-version.cjs');

const statusPath = '/api/sessions/default';
const qrPath = '/api/default/auth/qr';
const versionPath = '/api/server/version';
const legacyCatalogPath = '/api/intelliman/legacy-catalog-inventory';
const groups = /^[0-9]{1,32}(-[0-9]{1,32})?@g\.us$/;

async function exclusive(path, token) {
    const file = await fs.open(path, 'wx', 0o600);
    try {
        await file.writeFile(token);
        await file.sync();
    } finally {
        await file.close();
    }
    assert.equal(await fs.readFile(path, 'utf8'), token);
}

function ownership(root, mounts, worker = false) {
    const directory = root + '/noweb';
    const owner = root + '/owner';
    const witness = owner + '/' + randomUUID();
    const token = randomUUID();
    const session = directory + '/default';
    let configured = false;
    let held = false;

    async function check(expectEmpty) {
        assert.ok(held);
        assert.equal(await fs.readFile(witness, 'utf8'), token);
        assert.ok((await fs.lstat(directory)).isDirectory());
        if (configured) {
            assert.ok((await fs.lstat(session)).isDirectory());
            assert.ok((await fs.lstat(session + '/.waha.session.config.json')).isFile());
        }
        if (worker) {
            const credentials = await fs.lstat(session + '/creds.json');
            assert.ok(credentials.isFile() && credentials.size > 0);
        }
        // Background checks must not leave a probe where first pairing expects an empty directory.
        const probe = (configured ? session : expectEmpty ? directory : owner) + '/.check-' + randomUUID();
        await exclusive(probe, token);
        await fs.unlink(probe);
        if (expectEmpty) {
            assert.ok(!configured && !worker);
            assert.deepEqual((await fs.readdir(root)).sort(), ['noweb', 'owner']);
            assert.equal((await fs.readdir(directory)).length, 0);
        }
    }

    async function verify(expectEmpty = false) {
        const value = await Promise.race([check(expectEmpty), sleep(4000, 'timeout', {ref: false})]);
        assert.equal(value, undefined);
    }

    async function acquire(bootstrap, active) {
        const lines = (await mounts()).split('\n');
        assert.ok(lines.some(line => line.split(' ')[4] === root && line.includes(' - cifs ')));
        if (bootstrap) {
            assert.ok(!worker);
            // Never claim an existing share for first pairing, even after an interrupted attempt.
            assert.deepEqual(await fs.readdir(root), []);
        }
        for (let i = 0; ; i++) {
            assert.ok(active());
            try {
                await fs.mkdir(owner);
                break;
            } catch (error) {
                if (error.code !== 'EEXIST' || i >= 60) throw error;
                await sleep(500);
            }
        }
        await exclusive(witness, token);
        held = true;
        if (bootstrap) {
            assert.deepEqual(await fs.readdir(root), ['owner']);
            await fs.mkdir(directory);
        }
        assert.ok((await fs.lstat(directory)).isDirectory());
        const entries = await fs.readdir(directory);
        if (entries.length) {
            assert.ok(!bootstrap);
            assert.deepEqual(entries, ['default']);
            configured = true;
        }
        assert.ok(configured || bootstrap);
        await verify(bootstrap);
    }

    async function release() {
        if (!held) return;
        await verify(!configured);
        await fs.unlink(witness);
        await fs.rmdir(owner);
        held = false;
    }

    return {acquire, verify, release, directory, get configured() { return configured; },
        async created() { configured = true; await verify(); }};
}

async function configure(claim, vendor, active) {
    for (let i = 0; ; i++) {
        assert.ok(active());
        try {
            const version = await (await vendor(versionPath)).json();
            assert.equal(version.version, '2026.11.1');
            assert.equal(version.engine, 'NOWEB');
            break;
        } catch (error) {
            if (error.cause?.code !== 'ECONNREFUSED' || i >= 120) throw error;
            await sleep(250);
        }
    }
    const sessions = async () => (await vendor('/api/sessions?all=true')).json();
    if (!claim.configured) {
        assert.deepEqual(await sessions(), []);
        await claim.verify(true);
        assert.ok(active());
        const created = await (await vendor('/api/sessions', 'POST', {
            name: 'default', start: false, config: {noweb: {store: {enabled: false}}}
        })).json();
        assert.equal(created.status, 'STOPPED');
        await claim.created();
    }
    const list = await sessions();
    assert.equal(list.length, 1);
    assert.equal(list[0].name, 'default');
    assert.equal(list[0].status, 'STOPPED');
    assert.equal(list[0].config.noweb.store.enabled, false);
    await claim.verify();
    assert.ok(active());
    await (await vendor(statusPath + '/start', 'POST')).arrayBuffer();
}

const shape = (data, fields) => assert.equal(Object.keys(data).sort().join(','), fields);

function validate(path, body) {
    assert.equal(body.session, 'default');
    assert.ok(typeof body.chatId === 'string' && groups.test(body.chatId));
    if (path === '/api/sendText') {
        shape(body, 'chatId,linkPreview,session,text');
        assert.equal(body.linkPreview, false);
        assert.ok(typeof body.text === 'string' && body.text.trim().length > 0);
        return;
    }
    assert.equal(path, '/api/sendImage');
    shape(body, 'caption,chatId,file,session');
    shape(body.file, 'data,filename,mimetype');
    assert.equal(typeof body.caption, 'string');
    const {data, mimetype, filename} = body.file;
    assert.equal(typeof data, 'string');
    const bytes = Buffer.from(data, 'base64');
    assert.ok(bytes.length <= 8 * 1024 * 1024 && bytes.toString('base64') === data);
    if (mimetype === 'image/jpeg') {
        assert.equal(filename, 'image.jpg');
        assert.ok(bytes.length > 3 && bytes.subarray(0, 3).equals(Buffer.from([255, 216, 255])));
    } else {
        assert.equal(mimetype, 'image/png');
        assert.equal(filename, 'image.png');
        assert.ok(bytes.length > 8 && bytes.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])));
    }
}

async function boundedJson(response, maximum) {
    const chunks = [];
    let size = 0;
    for await (const raw of response.body) {
        const chunk = Buffer.from(raw);
        size += chunk.length;
        assert.ok(size <= maximum);
        chunks.push(chunk);
    }
    return JSON.parse(Buffer.concat(chunks, size).toString('utf8'));
}

function handler({secret, worker, legacyCatalog = false, start, ready, verify, vendor}) {
    return async function handle(req, res) {
        const supplied = Buffer.from(req.headers['x-api-key'] || '');
        const fail = code => res.writeHead(code, {'Cache-Control': 'no-store'}).end();
        if (supplied.length !== 64 || !timingSafeEqual(supplied, Buffer.from(secret))) return fail(403);
        const post = req.method === 'POST';
        const path = req.url;
        if (post) {
            if (!worker || !['/api/sendText', '/api/sendImage'].includes(path)) return fail(403);
            if (!/^application\/json(;|$)/i.test(req.headers['content-type'] || '')) return fail(400);
        } else if (req.method !== 'GET') {
            return fail(403);
        } else if (path === legacyCatalogPath) {
            // Explicitly enabled while the existing private operator owns the
            // running session. A catalog read never wakes a stopped sender.
            if (worker || !legacyCatalog) return fail(403);
        } else if (![statusPath, versionPath, qrPath].includes(path)) {
            return fail(403);
        } else if (path !== qrPath) {
            start();
        }
        if (!ready()) return fail(503);
        const controller = new AbortController();
        res.on('close', () => controller.abort());
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(18000)]);
        const owned = async () => {
            await verify();
            signal.throwIfAborted();
            assert.ok(ready());
        };
        const state = async () => {
            const session = await (await vendor(statusPath, 'GET', undefined, signal)).json();
            assert.equal(session.name, 'default');
            assert.ok(['WORKING', 'STARTING', 'FAILED', 'STOPPED', 'SCAN_QR_CODE'].includes(session.status));
            return {name: 'default', status: session.status};
        };
        let data;
        let type = 'application/json';
        if (post) {
            let raw = '';
            for await (const chunk of req.setEncoding('utf8')) {
                raw += chunk;
                if (raw.length > 12 * 1024 * 1024) return fail(413);
            }
            const body = JSON.parse(raw);
            validate(path, body);
            const session = await state();
            assert.equal(session.status, 'WORKING');
            await owned();
            const result = await (await vendor(path, 'POST', body, signal)).json();
            assert.equal(result.key.remoteJid, body.chatId);
            assert.equal(result.key.fromMe, true);
            assert.ok(typeof result.key.id === 'string' && result.key.id.trim());
            data = {key: {id: result.key.id, remoteJid: body.chatId, fromMe: true}};
        } else if (path === legacyCatalogPath) {
            const get = (route, maximum) => vendor(route, 'GET', undefined, signal)
                .then(response => boundedJson(response, maximum));
            const account = async () => {
                assert.equal((await state()).status, 'WORKING');
                await owned();
                const me = await get('/api/sessions/default/me', 64 * 1024);
                assert.ok(/^[0-9]{1,32}@(c\.us|s\.whatsapp\.net|lid)$/.test(me.id || ''));
                assert.ok(me.lid == null || /^[0-9]{1,32}@lid$/.test(me.lid));
                return {id: me.id, lid: me.lid ?? null};
            };
            const before = await account();
            const groups = await get('/api/default/groups', 4 * 1024 * 1024);
            const count = await get('/api/default/groups/count', 64 * 1024);
            assert.deepEqual(await account(), before);
            assert.ok(Number.isInteger(count.count) && count.count >= 0 && count.count <= 2000);
            assert.ok(groups && typeof groups === 'object' && !Array.isArray(groups) && Object.keys(groups).length === count.count);
            // This response stays on the authenticated owning host. The UI
            // maps it to logical aliases and opaque choices, never these IDs.
            data = {account: before, groups, count: {count: count.count}};
        } else if (path === statusPath) {
            data = await state();
        } else if (path === versionPath) {
            const runtime = await (await vendor(path, 'GET', undefined, signal)).json();
            data = {version: runtime.version, engine: runtime.engine};
        } else {
            const session = await state();
            assert.equal(session.status, 'SCAN_QR_CODE');
            await owned();
            const qr = await vendor(path, 'GET', undefined, signal);
            type = 'image/png';
            assert.equal(qr.headers.get('content-type')?.split(';')[0], type);
            data = Buffer.from(await qr.arrayBuffer());
            assert.ok(data.length <= 256 * 1024);
        }
        await owned();
        res.writeHead(200, {'Cache-Control': 'no-store', 'Content-Type': type, 'X-Intelliman-Guard': 'owned-v1'});
        res.end(Buffer.isBuffer(data) ? data : JSON.stringify(data));
    };
}

function main() {
    const secret = process.env.WHATSAPP_SENDER_GUARD_KEY;
    const mode = process.env.INTELLIMAN_SENDER_MODE;
    if (!/^[0-9a-f]{64}$/.test(secret || '') || !['worker', 'operator', 'bootstrap'].includes(mode)) process.exit(1);
    const claim = ownership('/mnt/sender', () => fs.readFile('/proc/self/mountinfo', 'utf8'), mode === 'worker');
    const key = randomBytes(32).toString('hex');
    let phase = 'idle';
    let child;
    let exited;
    let startup;
    let monitor;
    let shutdown;
    const active = () => phase === 'starting' || phase === 'ready';
    const ready = () => phase === 'ready';

    async function vendor(path, method = 'GET', data, signal = AbortSignal.timeout(3500)) {
        const response = await fetch('http://127.0.0.1:3001' + path, {method, signal, redirect: 'error',
            headers: {'X-Api-Key': key, 'Content-Type': 'application/json', Accept: path === qrPath ? 'image/png' : 'application/json'},
            body: data ? JSON.stringify(data) : undefined});
        assert.ok(response.status === 200 || (method === 'POST' && response.status === 201));
        return response;
    }

    function stop(fault) {
        if (shutdown) return shutdown;
        phase = 'stopping';
        shutdown = (async () => {
            if (child) {
                if (child.exitCode === null && !child.signalCode) {
                    child.kill(fault ? 'SIGKILL' : 'SIGTERM');
                    await Promise.race([exited, sleep(8000, null, {ref: false})]);
                    if (child.exitCode === null && !child.signalCode) child.kill('SIGKILL');
                }
                await exited;
            }
            // Faults leave the exclusive claim for manual investigation.
            if (!fault) {
                await startup?.catch(() => {});
                await monitor;
                await claim.release();
            }
            process.exit(fault ? 1 : 0);
        })().catch(() => process.exit(1));
        return shutdown;
    }

    async function run() {
        await claim.acquire(mode === 'bootstrap', active);
        const version = await senderWebVersion();
        const root = await fs.mkdtemp('/tmp/dispatch-');
        await fs.symlink(claim.directory, root + '/noweb');
        await claim.verify();
        assert.ok(active());
        child = spawn(process.execPath, ['dist/main'], {cwd: '/app', stdio: 'ignore', env: {
            PATH: process.env.PATH, HOME: '/tmp', PORT: '3001', WAHA_API_KEY: key,
            WHATSAPP_DEFAULT_ENGINE: 'NOWEB', WAHA_LOCAL_STORE_BASE_DIR: root, WAHA_NAMESPACE: 'metadata',
            WAHA_NOWEB_WA_VERSION: version, NODE_OPTIONS: '--network-family-autoselection-attempt-timeout=2000',
            WAHA_WORKER_RESTART_SESSIONS: 'False', WHATSAPP_RESTART_ALL_SESSIONS: 'False',
            WAHA_PRINT_QR: 'False', WAHA_DASHBOARD_ENABLED: 'False', WHATSAPP_SWAGGER_ENABLED: 'False'
        }});
        exited = once(child, 'exit');
        exited.then(() => stop(true), () => stop(true));
        monitor = (async () => {
            while (active()) {
                await claim.verify();
                await sleep(2000);
            }
        })();
        monitor.catch(() => stop(true));
        await configure(claim, vendor, active);
        assert.ok(active());
        phase = 'ready';
    }

    function start() {
        if (phase !== 'idle') return;
        phase = 'starting';
        startup = run();
        startup.catch(() => stop(true));
    }

    async function verify() {
        try {
            await claim.verify();
        } catch {
            stop(true);
            throw Error();
        }
    }

    process.on('SIGTERM', () => stop(false));
    process.on('SIGINT', () => stop(false));
    const handle = handler({secret, worker: mode === 'worker',
        legacyCatalog: mode === 'operator' && process.env.INTELLIMAN_LEGACY_GROUP_INVENTORY === 'TEST',
        start, ready, verify, vendor});
    createServer((req, res) => {
        handle(req, res).catch(() => {
            if (!res.headersSent) res.writeHead(503, {'Cache-Control': 'no-store'});
            res.end();
        });
    }).listen(3000, '127.0.0.1');
}

module.exports = {ownership, configure, handler, validate};
if (require.main === module) main();
