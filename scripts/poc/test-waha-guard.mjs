// IM-102 (#8) F04. Local fault injection only. Never attach a real session.
import assert from 'node:assert/strict';
import {spawn, spawnSync} from 'node:child_process';
import {randomBytes, randomUUID} from 'node:crypto';
import {once} from 'node:events';
import {constants as flags} from 'node:fs';
import {chmod, lstat, mkdir, open, readdir, readFile, readlink, rename, unlink} from 'node:fs/promises';
import {networkInterfaces} from 'node:os';
import {fileURLToPath} from 'node:url';
import {setTimeout as sleep} from 'node:timers/promises';

const root = '/app/.sessions';
const mount = root + '/noweb';
const sessionDir = mount + '/default';
const lock = mount + '/.owner';
const sessionCheck = fileURLToPath(new URL('waha-session.mjs', import.meta.url));

async function checkStorage(owner, state) {
    const held = await owner.stat();
    const current = await lstat(lock);
    if (!held.isFile() || held.dev !== current.dev || held.ino !== current.ino) throw Error();
    // NOWEB discovers session directories on startup. Let the vendor create its own.
    state.created ||= (await readdir(mount)).includes('default');
    const target = state.created ? sessionDir : mount;
    if (!(await lstat(target)).isDirectory()) throw Error();
    const marker = target + '/.probe-' + randomUUID();
    const value = randomUUID();
    const file = await open(marker, 'wx', 0o600);
    try {
        await file.writeFile(value);
        await file.sync();
    } finally {
        await file.close();
    }
    if (await readFile(marker, 'utf8') !== value) throw Error();
    await unlink(marker);
}

// The open description stays locked through child exit. No C# worker owns it.
// Guard only this disposable Linux lab. A local inode check cannot fence an SMB lease.
async function supervise(ready) {
    const owner = await open(lock, flags.O_CREAT | flags.O_RDWR | flags.O_NOFOLLOW, 0o600);
    try {
        const result = spawnSync('flock', ['--nonblock', '--conflict-exit-code', '73', '3'], {
            stdio: ['ignore', 'ignore', 'ignore', owner.fd], timeout: 2000
        });
        if (result.status === 73) return 'busy';
        assert.equal(result.status, 0);
        const state = {created: false};
        await checkStorage(owner, state);
        const runtime = spawn(process.execPath, ['dist/main'], {
            cwd: '/app', stdio: ['ignore', 'ignore', 'ignore', owner.fd]
        });
        const exited = once(runtime, 'exit');
        const stopped = exited.then(() => 'exited');
        try {
            ready(runtime);
            for (;;) {
                const timeout = sleep(2000, 'timeout', {ref: false});
                const check = checkStorage(owner, state).catch(error => error.code || 'invalid');
                const reason = await Promise.race([check, timeout, stopped]);
                if (reason) {
                    assert.ok(runtime.kill('SIGKILL'));
                    const [, signal] = await exited;
                    assert.equal(signal, 'SIGKILL');
                    return reason;
                }
                assert.notEqual(await Promise.race([sleep(500), stopped]), 'exited');
            }
        } finally {
            if (runtime.exitCode === null && !runtime.signalCode) runtime.kill('SIGKILL');
            await exited;
        }
    } finally {
        await owner.close();
    }
}

async function session(phase) {
    const child = spawn(process.execPath, [sessionCheck, phase], {stdio: 'ignore'});
    const [status] = await once(child, 'exit');
    assert.equal(status, 0);
}

async function inject(phase, fault, expected) {
    const started = Promise.withResolvers();
    const guarded = supervise(started.resolve);
    const runtime = await Promise.race([started.promise, guarded.then(() => assert.fail())]);
    const pid = runtime.pid;
    try {
        await session(phase);
        for (const stream of [1, 2]) assert.equal(await readlink('/proc/' + pid + '/fd/' + stream), '/dev/null');
        assert.equal(await supervise(assert.fail), 'busy');
        assert.equal(runtime.exitCode, null);
        assert.equal(runtime.signalCode, null);
        const before = performance.now();
        await fault();
        assert.equal(await guarded, expected);
        assert.throws(() => process.kill(pid, 0), {code: 'ESRCH'});
        const elapsed = Math.ceil(performance.now() - before);
        console.log('PASS  Fault ' + expected + ' to confirmed process exit in ' + elapsed + ' ms.');
    } finally {
        if (runtime.exitCode === null && !runtime.signalCode) runtime.kill('SIGKILL');
    }
}

async function main() {
    assert.equal(process.version, 'v24.22.3');
    assert.notEqual(process.getuid(), 0);
    assert.ok(Object.values(networkInterfaces()).flat().every(entry => entry.internal));
    assert.ok((await readFile('/proc/self/mountinfo', 'utf8')).split('\n')
        .some(line => line.split(' ')[4] === root && line.includes(' - tmpfs ')));
    assert.deepEqual(await readdir(root), []);
    process.env = {
        PATH: process.env.PATH, HOME: '/tmp', WAHA_API_KEY: randomBytes(32).toString('hex'),
        WHATSAPP_DEFAULT_ENGINE: 'NOWEB', WAHA_LOCAL_STORE_BASE_DIR: root, WAHA_NAMESPACE: 'metadata',
        WAHA_WORKER_RESTART_SESSIONS: 'False', WHATSAPP_RESTART_ALL_SESSIONS: 'False',
        WAHA_PRINT_QR: 'False', WAHA_DASHBOARD_ENABLED: 'False', WHATSAPP_SWAGGER_ENABLED: 'False'
    };
    await mkdir(mount);
    await inject('create', () => chmod(sessionDir, 0o500), 'EACCES');
    await assert.rejects(supervise(assert.fail), {code: 'EACCES'});
    console.log('PASS  Lost write permission stopped WAHA and prevented restart.');
    await chmod(sessionDir, 0o700);
    await inject('surviving', () => rename(lock, lock + '.old'), 'ENOENT');
    console.log('PASS  Restored runtime stopped on lock path loss.');
    console.log('PASS  Stopped session, competing owner refused and both output streams discarded.');
}

main().catch(() => {
    console.error('FAIL  Isolated WAHA guard experiment.');
    process.exit(1);
});
