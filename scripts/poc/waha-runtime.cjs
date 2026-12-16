// IM-102 #8. Two manual TEST jobs, no linked accounts. Exercise a stopped WAHA runtime.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {randomUUID} = require('node:crypto');
const {once} = require('node:events');
const {lstat, mkdir, open, readFile, readlink, rename, rmdir, symlink, unlink, writeFile} = require('node:fs/promises');
const {join} = require('node:path');
const {setTimeout: sleep} = require('node:timers/promises');

const phase = process.env.INTELLIMAN_FILES_PHASE;
const run = process.env.INTELLIMAN_STORAGE_FIXTURE;
const share = '/mnt/synthetic';
const prefix = join(share, run + '.');
const files = prefix + 'runtime';
const claim = prefix + 'guard';
const root = '/tmp/intelliman-runtime';
const token = randomUUID();
const witness = join(claim, token);
const marker = name => writeFile(prefix + name, run, {flag: 'wx'});
const config = join(files, 'default', '.waha.session.config.json');
const control = '/mnt/test-control';
const app = 'http://127.0.0.1:8080';
const sender = '/operator/whatsapp/sender/';
const signal = name => writeFile(join(control, name), '', {flag: 'wx'});

async function waitControl(name) {
    const path = join(control, name);
    const deadline = Date.now() + 60000;
    do {
        try {
            return await lstat(path);
        } catch (error) {
            if (error.code !== 'ENOENT') throw error;
        }
        await sleep(250);
    } while (Date.now() < deadline);
    throw Error();
}

function get(path, access) {
    const headers = {Connection: 'close'};
    if (access) headers.Authorization = 'Bearer ' + access;
    return fetch(app + path, {headers, redirect: 'error', signal: AbortSignal.timeout(7000)});
}

async function operator(access, ready) {
    for (let attempt = 0; ; attempt++) {
        try {
            assert.equal((await get('/health')).status, 200);
            break;
        } catch (error) {
            if (error.cause?.code !== 'ECONNREFUSED' || attempt >= 120) throw error;
            await sleep(250);
        }
    }
    assert.equal((await get('/alive')).status, 200);
    assert.equal((await get(sender + 'qr')).status, 403);
    const status = await get(sender + 'status', access);
    const qr = await get(sender + 'qr', access);
    for (const response of [status, qr]) assert.match(response.headers.get('cache-control') || '', /no-store/);
    assert.equal(status.status, ready ? 200 : 503);
    assert.equal(qr.status, ready ? 409 : 503);
    if (ready) assert.deepEqual(await status.json(), {status: 'STOPPED'});
}

async function crashDispatcher(access, env) {
    await signal('crash');
    assert.ok((await waitControl('exited')).isFile());
    await assert.rejects(get('/health'), error => error.cause?.code === 'ECONNREFUSED');
    await session('surviving', env);
    await marker('crashed');
    await wait('refused-again');
    await assert.rejects(get('/health'), error => error.cause?.code === 'ECONNREFUSED');
    await session('surviving', env);
    await signal('restart');
    await operator(access, true);
}

async function wait(name) {
    const deadline = Date.now() + 150000;
    do {
        try {
            if (await readFile(prefix + name, 'utf8') === run) return;
        } catch (error) {
            if (error.code !== 'ENOENT') throw error;
        }
        await sleep(500);
    } while (Date.now() < deadline);
    throw Error();
}

async function acquire() {
    await mkdir(claim);
    await writeFile(witness, token, {flag: 'wx'});
}

// Check both the unique witness and the actual vendor directory. Never expire or steal a claim.
async function check(configured) {
    if (await readFile(witness, 'utf8').catch(() => null) !== token) return 'ownership';
    try {
        if (configured && !(await lstat(config)).isFile()) return 'storage';
        const path = join(files, '.write-' + randomUUID());
        const handle = await open(path, 'wx');
        try {
            await handle.writeFile(token);
            await handle.sync();
        } finally {
            await handle.close();
        }
        assert.equal(await readFile(path, 'utf8'), token);
        await unlink(path);
    } catch {
        return 'storage';
    }
}

async function session(phase, env) {
    const checker = spawn(process.execPath, ['--input-type=module', '--eval', process.argv[1], '--', 'check', phase],
        {env, stdio: 'ignore', timeout: 45000, killSignal: 'SIGKILL'});
    const [code] = await once(checker, 'exit');
    assert.equal(code, 0);
}

async function supervise(runtime, exited, state) {
    const stopped = exited.then(() => 'exited');
    for (;;) {
        const result = await Promise.race([check(state.configured), stopped, sleep(4000, 'timeout', {ref: false})]);
        if (result) {
            assert.notEqual(result, 'exited');
            assert.ok(runtime.kill('SIGKILL'));
            const [, signal] = await exited;
            assert.equal(signal, 'SIGKILL');
            return result;
        }
        assert.notEqual(await Promise.race([sleep(500), stopped]), 'exited');
    }
}

async function runStopped(first, access, key) {
    await acquire();
    if (first) await mkdir(files);
    else assert.ok((await lstat(config)).isFile());
    await symlink(files, join(root, 'noweb'));
    assert.equal(await check(!first), undefined);
    const env = {
        PATH: process.env.PATH, HOME: '/tmp', WAHA_API_KEY: key,
        WHATSAPP_DEFAULT_ENGINE: 'NOWEB', WAHA_LOCAL_STORE_BASE_DIR: root, WAHA_NAMESPACE: 'metadata',
        WAHA_WORKER_RESTART_SESSIONS: 'False', WHATSAPP_RESTART_ALL_SESSIONS: 'False',
        WAHA_PRINT_QR: 'False', WAHA_DASHBOARD_ENABLED: 'False', WHATSAPP_SWAGGER_ENABLED: 'False'
    };
    const runtime = spawn(process.execPath, ['dist/main'], {cwd: '/app', env, stdio: 'ignore'});
    const exited = once(runtime, 'exit');
    const state = {configured: !first};
    const guarded = supervise(runtime, exited, state);
    try {
        const ready = async () => {
            await session(first ? 'create' : 'restored', env);
            state.configured = true;
            for (const stream of [1, 2]) {
                assert.equal(await readlink('/proc/' + runtime.pid + '/fd/' + stream), '/dev/null');
            }
            await operator(access, true);
            if (first) {
                await marker('held');
                await wait('refused');
                await crashDispatcher(access, env);
            }
            assert.equal(await check(true), undefined);
        };
        await Promise.race([ready(), guarded.then(() => assert.fail())]);
        assert.equal(runtime.exitCode, null);
        assert.equal(runtime.signalCode, null);
        // Hide only this disposable run's directory or witness. The share itself stays online.
        if (first) await rename(files, files + '.offline');
        else await rename(witness, join(claim, 'lost'));
        assert.equal(await guarded, first ? 'storage' : 'ownership');
        assert.throws(() => process.kill(runtime.pid, 0), {code: 'ESRCH'});
        await operator(access, false);
    } finally {
        if (runtime.exitCode === null && !runtime.signalCode) runtime.kill('SIGKILL');
        await exited;
    }
}

async function main() {
    assert.equal(process.version, 'v24.22.3');
    assert.match(run, /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/);
    assert.ok(['holder', 'successor'].includes(phase));
    await mkdir(root);
    assert.notEqual((await lstat(root)).dev, (await lstat(share)).dev);
    assert.notEqual((await lstat(control)).dev, (await lstat(share)).dev);
    assert.ok((await waitControl('keys')).isFIFO());
    const [access, key] = (await readFile(join(control, 'keys'), 'utf8')).split('\n');
    assert.match(access, /^[0-9a-f]{64}$/);
    assert.match(key, /^[0-9a-f]{64}$/);
    assert.notEqual(access, key);
    await operator(access, false);
    if (phase === 'holder') {
        await runStopped(true, access, key);
        // Only the confirmed process exit and restored write access allow clean release.
        await rename(files + '.offline', files);
        assert.equal(await check(true), undefined);
        await unlink(witness);
        await rmdir(claim);
        await marker('released');
        await wait('acquired');
        await assert.rejects(acquire(), {code: 'EEXIST'});
    } else {
        await wait('held');
        await assert.rejects(acquire(), {code: 'EEXIST'});
        await marker('refused');
        await wait('crashed');
        await operator(access, false);
        await assert.rejects(acquire(), {code: 'EEXIST'});
        await marker('refused-again');
        await wait('released');
        await runStopped(false, access, key);
        // An invalidated witness leaves the claim in place even after the process exits.
        await assert.rejects(acquire(), {code: 'EEXIST'});
        await marker('acquired');
    }
    await signal('complete');
}

main().then(() => console.log('OK')).catch(() => process.exit(1));
