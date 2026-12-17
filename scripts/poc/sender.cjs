// IM-102 #8. Executed inside the pinned TEST WAHA image. Only Dispatcher can start the supervised WAHA process.
'use strict';
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {randomBytes, randomUUID, timingSafeEqual} = require('node:crypto');
const {once} = require('node:events');
const fs = require('node:fs/promises');
const {createServer} = require('node:http');
const {setTimeout: sleep} = require('node:timers/promises');

const share = '/mnt/sender';
const directory = share + '/noweb';
const claim = share + '/owner';
const config = directory + '/default/.waha.session.config.json';
const witness = claim + '/' + randomUUID();
const owner = randomUUID();
const key = randomBytes(32).toString('hex');
const secret = process.env.INTELLIMAN_OBSERVER;
const statusPath = '/api/sessions/default';
const qrPath = '/api/default/auth/qr';
const destinationsPath = '/api/intelliman/destinations';
// Only the separate trial export embeds the fixed-content module.
const trial = typeof senderTrial !== 'undefined';
// Only the two purpose-built queue exports include queueAccess.
const queue = typeof queueAccess !== 'undefined' ? queueAccess : null;
const restricted = trial || queue !== null;
const operations = queue ? queue.routes : trial ? ['/api/intelliman/preview','/api/intelliman/deliver'] : [];
let perform;
let readingGroups = false;
let phase = 'idle';
let runtime;
let exited;
let configured = false;
let acquired = false;
let shutdown;
let monitor;

async function writeChecked(path, value) {
    const file = await fs.open(path, 'wx', 0o600);
    try {
        await file.writeFile(value);
        await file.sync();
    } finally {
        await file.close();
    }
    assert.equal(await fs.readFile(path, 'utf8'), value);
}

async function check() {
    assert.equal(await fs.readFile(witness, 'utf8'), owner);
    if (configured) assert.ok((await fs.lstat(config)).isFile());
    assert.ok((await fs.lstat(directory)).isDirectory());
    // A healthy claim does not imply WAHA can update its configuration or keys.
    // During initial creation the session directory does not exist yet.
    const target = configured ? directory + '/default' : directory;
    assert.ok((await fs.lstat(target)).isDirectory());
    const probe = target + '/.check-' + randomUUID();
    await writeChecked(probe, owner);
    await fs.unlink(probe);
}

async function boundedCheck() {
    const result = await Promise.race([check(), sleep(4000, 'timeout', {ref: false})]);
    assert.equal(result, undefined);
}

async function acquire() {
    // Never use the container's local directory in place of a missing SMB mount.
    const mounts = (await fs.readFile('/proc/self/mountinfo', 'utf8')).split('\n');
    assert.ok(mounts.some(line => line.split(' ')[4] === share && line.includes(' - cifs ')));
    for (let attempt = 0; ; attempt++) {
        assert.equal(phase, 'starting');
        try {
            await fs.mkdir(claim);
            break;
        } catch (error) {
            if (error.code !== 'EEXIST' || attempt >= 60) throw error;
            await sleep(500);
        }
    }
    await writeChecked(witness, owner);
    acquired = true;
    try {
        await fs.mkdir(directory);
    } catch (error) {
        if (error.code !== 'EEXIST') throw error;
        assert.ok((await fs.lstat(directory)).isDirectory());
    }
    const entries = await fs.readdir(directory);
    if (entries.length) {
        // Never create a new session over a partially missing one.
        assert.deepEqual(entries, ['default']);
        assert.ok((await fs.lstat(directory + '/default')).isDirectory());
        configured = true;
    }
    await boundedCheck();
}

async function vendor(path, method = 'GET', data, signal = AbortSignal.timeout(3500)) {
    const response = await fetch('http://127.0.0.1:3001' + path, {
        redirect: 'error', method, signal,
        headers: {'X-Api-Key': key, 'Content-Type': 'application/json', Accept: path === qrPath ? 'image/png' : 'application/json'},
        body: data ? JSON.stringify(data) : undefined
    });
    assert.ok(response.status === 200 || (method === 'POST' && response.status === 201));
    return response;
}

async function configure() {
    for (let attempt = 0; ; attempt++) {
        assert.equal(phase, 'starting');
        try {
            const version = await (await vendor('/api/server/version')).json();
            assert.equal(version.version, '2026.11.1');
            assert.equal(version.engine, 'NOWEB');
            break;
        } catch (error) {
            if (error.cause?.code !== 'ECONNREFUSED' || attempt >= 120) throw error;
            await sleep(250);
        }
    }
    const sessions = () => vendor('/api/sessions?all=true').then(response => response.json());
    if (!configured) {
        assert.equal((await sessions()).length, 0);
        const created = await (await vendor('/api/sessions', 'POST', {
            name: 'default', start: false, config: {noweb: {store: {enabled: false}}}
        })).json();
        assert.equal(created.status, 'STOPPED');
        configured = true;
    }
    const list = await sessions();
    assert.equal(list.length, 1);
    assert.equal(list[0].name, 'default');
    assert.equal(list[0].status, 'STOPPED');
    assert.equal(list[0].config.noweb.store.enabled, false);
    await boundedCheck();
    assert.equal(phase, 'starting');
    await (await vendor(statusPath + '/start', 'POST')).arrayBuffer();
    assert.equal(phase, 'starting');
    phase = 'ready';
}

async function run() {
    await acquire();
    if (restricted) {
        assert.ok(configured);
        const settings = {
            root:share, key:Buffer.from(secret, 'hex'), inventory:senderDestinations,
            owned:async () => {
                if (phase !== 'ready') return false;
                await boundedCheck();
                if (queue && !await queue.linked(share)) return false;
                return phase === 'ready';
            },
            read:async (path, signal) => (await vendor(path, 'GET', undefined, signal)).json(),
            submit:async (path, payload, signal) => {
                assert.equal(phase, 'ready');
                return (await vendor(path, 'POST', payload, signal)).json();
            }
        };
        perform = queue ? queue.connect(settings) : await senderTrial.create(settings);
    }
    const version = await senderWebVersion();
    await boundedCheck();
    const root = await fs.mkdtemp('/tmp/sender-');
    await fs.symlink(directory, root + '/noweb');
    assert.equal(phase, 'starting');
    runtime = spawn(process.execPath, ['dist/main'], {cwd: '/app', stdio: 'ignore', env: {
        PATH: process.env.PATH, HOME: '/tmp', PORT: '3001', WAHA_API_KEY: key,
        WHATSAPP_DEFAULT_ENGINE: 'NOWEB', WAHA_LOCAL_STORE_BASE_DIR: root, WAHA_NAMESPACE: 'metadata',
        WAHA_NOWEB_WA_VERSION: version,
        NODE_OPTIONS: '--network-family-autoselection-attempt-timeout=2000',
        WAHA_WORKER_RESTART_SESSIONS: 'False', WHATSAPP_RESTART_ALL_SESSIONS: 'False',
        WAHA_PRINT_QR: 'False', WAHA_DASHBOARD_ENABLED: 'False', WHATSAPP_SWAGGER_ENABLED: 'False'
    }});
    exited = once(runtime, 'exit');
    const monitored = async () => {
        while (phase === 'starting' || phase === 'ready') {
            await boundedCheck();
            await sleep(2000);
        }
    };
    monitor = monitored();
    await Promise.race([exited, monitor, configure().then(() => exited)]);
    if (!shutdown) throw Error();
}

function stop(fault) {
    if (shutdown) return shutdown;
    phase = 'stopping';
    shutdown = (async () => {
        if (runtime) {
            if (runtime.exitCode === null && !runtime.signalCode) {
                runtime.kill(fault ? 'SIGKILL' : 'SIGTERM');
                await Promise.race([exited, sleep(8000, null, {ref: false})]);
                if (runtime.exitCode === null && !runtime.signalCode) runtime.kill('SIGKILL');
            }
            await exited;
        }
        // Storage faults and uncertain exits leave a claim for private investigation.
        if (acquired && !fault) {
            await monitor;
            await boundedCheck();
            await fs.unlink(witness);
            await fs.rmdir(claim);
        }
        process.exit(fault ? 1 : 0);
    })().catch(() => process.exit(1));
    return shutdown;
}

function reply(res, code, data) {
    res.writeHead(code, {'Content-Type': 'application/json', 'Cache-Control': 'no-store'});
    res.end(data ? JSON.stringify(data) : '');
}

async function handle(req, res) {
    const supplied = Buffer.from(req.headers['x-api-key'] || '');
    if (supplied.length !== 64 || !timingSafeEqual(supplied, Buffer.from(secret))) return reply(res, 403);
    if (req.method === 'POST' && operations.includes(req.url)) {
        if (phase !== 'ready' || !perform || !/^application\/json(;|$)/i.test(req.headers['content-type'] || '')) return reply(res, 503);
        const op = req.url.slice(req.url.lastIndexOf('/') + 1);
        const controller = new AbortController();
        res.on('close', () => controller.abort());
        const budget = op === 'direct' ? 20000 : op.endsWith('preview') ? 17000 : 78000;
        const deadline = AbortSignal.any([controller.signal, AbortSignal.timeout(budget)]);
        let raw = '';
        for await (const chunk of req.setEncoding('utf8')) {
            if ((raw += chunk).length > 2048) return reply(res, 400);
        }
        const outcome = await perform(op, JSON.parse(raw), deadline);
        if (phase !== 'ready' || deadline.aborted) return reply(res, 503);
        if (queue && op === 'direct') {
            if (outcome !== true) return reply(res, 409);
            res.writeHead(204, {'X-Intelliman-Trial':queue.run,'Cache-Control':'no-store'});
            return res.end();
        }
        return reply(res, 200, outcome);
    }
    if (req.method !== 'GET' || !(restricted ? [statusPath] : [statusPath, qrPath, destinationsPath]).includes(req.url)) return reply(res, 403);
    const status = value => reply(res, 200, {name: 'default', status: value});
    if (queue && !await queue.permitted(share)) return status('FAILED');
    if (phase === 'idle' && req.url === statusPath) {
        phase = 'starting';
        run().catch(() => stop(true));
    }
    if (phase === 'starting' && req.url === statusPath) return status('STARTING');
    if (phase !== 'ready') return reply(res, 503);
    if (req.url === destinationsPath) {
        if (readingGroups) return reply(res, 503);
        readingGroups = true;
        try {
            // One deadline for all six fixed GETs, shorter than the Dispatcher's timeout.
            const deadline = AbortSignal.timeout(17000);
            const get = async path => {
                assert.equal(phase, 'ready');
                return (await vendor(path, 'GET', undefined, deadline)).json();
            };
            const rows = await senderDestinations.observe(get, Buffer.from(secret, 'hex'));
            if (phase !== 'ready' || deadline.aborted) return reply(res, 503);
            return reply(res, 200, rows);
        } finally {
            readingGroups = false;
        }
    }
    const response = await vendor(req.url);
    if (req.url === statusPath) {
        const state = await response.json();
        assert.equal(state.name, 'default');
        assert.ok(['SCAN_QR_CODE', 'WORKING', 'STOPPED', 'FAILED', 'STARTING'].includes(state.status));
        if (phase === 'ready') return status(state.status);
    } else {
        assert.ok(response.headers.get('content-type')?.startsWith('image/png'));
        const png = Buffer.from(await response.arrayBuffer());
        if (phase === 'ready' && png.length <= 256 * 1024) {
            res.writeHead(200, {'Content-Type': 'image/png', 'Cache-Control': 'no-store'});
            return res.end(png);
        }
    }
    return reply(res, 503);
}

if (!/^[a-f0-9]{64}$/.test(secret || '')) process.exit(1);
process.on('SIGTERM', () => stop(false));
process.on('SIGINT', () => stop(false));
createServer((req, res) => {
    handle(req, res).catch(() => reply(res, 503));
}).listen(3000, '127.0.0.1');
