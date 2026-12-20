// IM-108. Only the new, locked reader volume is mounted. Vendor state stays
// disposable until the pinned runtime confirms a single stopped configuration.
'use strict';
const assert = require('node:assert/strict');
const {execFileSync, spawn} = require('node:child_process');
const {randomBytes} = require('node:crypto');
const {once} = require('node:events');
const fs = require('node:fs/promises');
const {setTimeout: sleep} = require('node:timers/promises');

const root = '/app/.sessions';
const session = '/noweb/default';
const config = session + '/.waha.session.config.json';

// Keep the original exclusive-open description locked until preparation ends.
// A stale claim is never removed, including on an interrupted first attempt.
async function claim(volume, work) {
    assert.ok((await fs.lstat(volume)).isDirectory());
    assert.equal((await fs.readdir(volume)).length, 0);
    const path = volume + '/.owner';
    const owner = await fs.open(path, 'wx', 0o600);
    try {
        execFileSync('flock', ['--nonblock', '3'], {stdio: ['ignore', 'ignore', 'ignore', owner.fd]});
        const held = await owner.stat({bigint: true});
        const fresh = async () => {
            assert.deepEqual(await fs.readdir(volume), ['.owner']);
            const current = await fs.lstat(path, {bigint: true});
            assert.ok(current.isFile() && current.nlink === 1n && current.dev === held.dev && current.ino === held.ino);
        };
        await fresh();
        await work(fresh);
    } finally {
        await owner.close();
    }
}

async function initialize() {
    await claim(root, prepare);
}

async function prepare(fresh) {
    const store = await fs.mkdtemp('/tmp/reader-');
    const key = randomBytes(32).toString('hex');
    const child = spawn(process.execPath, ['dist/main'], {cwd: '/app', stdio: 'ignore', env: {
        PATH: process.env.PATH, HOME: '/tmp', PORT: '3000', WAHA_API_KEY: key,
        WHATSAPP_DEFAULT_ENGINE: 'NOWEB', WAHA_LOCAL_STORE_BASE_DIR: store, WAHA_NAMESPACE: 'metadata',
        WAHA_WORKER_RESTART_SESSIONS: 'False', WHATSAPP_RESTART_ALL_SESSIONS: 'False',
        WAHA_PRINT_QR: 'False', WAHA_DASHBOARD_ENABLED: 'False', WHATSAPP_SWAGGER_ENABLED: 'False'
    }});
    const exited = once(child, 'exit');
    async function request(path, data) {
        const response = await fetch('http://127.0.0.1:3000/api/' + path, {
            method: data ? 'POST' : 'GET', signal: AbortSignal.timeout(3500), redirect: 'error',
            headers: {'X-Api-Key': key, 'Content-Type': 'application/json'}, body: JSON.stringify(data)
        });
        assert.ok(response.ok);
        return response.json();
    }
    try {
        for (let i = 0; ; i++) {
            assert.ok(child.exitCode === null && !child.signalCode);
            try {
                const version = await request('server/version');
                assert.equal(version.version, '2026.11.1');
                assert.equal(version.engine, 'NOWEB');
                break;
            } catch (error) {
                if (error.cause?.code !== 'ECONNREFUSED' || i >= 120) throw error;
                await sleep(250);
            }
        }
        assert.deepEqual(await request('sessions?all=true'), []);
        await fresh();
        const created = await request('sessions', {
            name: 'default', start: false, config: {noweb: {store: {enabled: false}}}
        });
        assert.equal(created.status, 'STOPPED');
        const sessions = await request('sessions?all=true');
        assert.equal(sessions.length, 1);
        assert.equal(sessions[0].name, 'default');
        assert.equal(sessions[0].status, 'STOPPED');
        assert.equal(sessions[0].config.noweb.store.enabled, false);
    } finally {
        child.kill('SIGKILL');
        await exited;
    }

    // Never persist vendor metadata, authentication files or an API key.
    assert.deepEqual(await fs.readdir(store + session), ['.waha.session.config.json']);
    assert.ok((await fs.lstat(store + config)).isFile());
    const bytes = await fs.readFile(store + config);
    assert.deepEqual(JSON.parse(bytes), {noweb: {markOnline: true, store: {enabled: false, fullSync: false}}});
    await fresh();
    await fs.mkdir(root + '/noweb', {mode: 0o700});
    await fs.mkdir(root + session, {mode: 0o700});
    await fs.writeFile(root + config, bytes, {flag: 'wx', mode: 0o600, flush: true});
    assert.deepEqual(await fs.readFile(root + config), bytes);
    console.log('New reader configuration verified stopped.');
}

module.exports = {claim};
