// IM-112 (#18). Runs only inside the isolated Linux guest on Mac or CI.
'use strict';

const assert = require('node:assert/strict');
const { spawn, execFileSync } = require('node:child_process');
const { once } = require('node:events');
const fs = require('node:fs');
const { setTimeout: delay } = require('node:timers/promises');

const env = {
    DIRECT_ISOLATED: 'synthetic',
    SSL_CERT_FILE: '/run/server.crt',
    DAPR_HOST_IP: '127.0.0.1',
    HOME: '/tmp',
    DOTNET_SYSTEM_GLOBALIZATION_INVARIANT: '1',
    NO_PROXY: '*',
    PATH: '/usr/local/bin:/usr/bin:/bin',
};
const topic = 'dispatchpostcommand';
const edge = 'intelliman-edge-test';
const sender = 'intelliman-sender-test';
const publisher = 'intelliman-edge-queues';
const receiver = 'intelliman-sender-test-bus';
const musl = '/lab/redis/ld-musl-x86_64.so.1';
const redis = ['--library-path', '/lab/redis'];
const children = new Set();
let stage = 'setup';

function fail() {
    console.error('FAIL', stage);
    for (const child of children) child.kill('SIGKILL');
    process.exit(1);
}

function start(exe, args) {
    const child = spawn(exe, args, { env, cwd: '/tmp', stdio: 'ignore' });
    children.add(child);
    child.done = once(child, 'exit').then(([code]) => {
        children.delete(child);
        return code;
    }, fail);
    return child;
}

function query(...args) {
    const output = execFileSync(musl, [...redis, '/lab/redis/redis-cli', '--json', ...args],
        { env, stdio: ['ignore', 'pipe', 'ignore'], timeout: 3000 });
    return JSON.parse(output.toString());
}

async function wait(child, probe) {
    for (let i = 0; i < 150 && children.has(child); i++) {
        if (await probe()) return;
        await delay(180);
    }
    fail();
}

function sidecar(id) {
    const dir = fs.mkdtempSync('/tmp/' + id + '-');
    const values = {
        redisHost: '127.0.0.1:6379',
        allowedTopics: topic,
        publishingScopes: id + '=' + (id === edge ? topic : ''),
        subscriptionScopes: id + '=' + (id === sender ? topic : ''),
    };
    const component = {
        apiVersion: 'dapr.io/v1alpha1',
        kind: 'Component',
        metadata: { name: id === edge ? publisher : receiver },
        spec: {
            type: 'pubsub.redis', version: 'v1',
            metadata: Object.entries(values).map(([name, value]) => ({ name, value })),
        },
        scopes: [id],
    };
    fs.writeFileSync(dir + '/bus.yaml', JSON.stringify(component));
    const args = [
        '--app-id', id, '--dapr-http-port', '3570', '--dapr-grpc-port', '55001',
        '--dapr-internal-grpc-port', '55002', '--dapr-public-port', '3571',
        '--dapr-listen-addresses', '127.0.0.1', '--dapr-internal-grpc-listen-address', '127.0.0.1',
        '--dapr-public-listen-address', '127.0.0.1', '--enable-metrics=false',
        '--resources-path', dir, '--log-level', 'warn',
    ];
    if (id === sender) args.push('--app-port', '5740');
    return start('/lab/daprd', args);
}

async function ready(id) {
    try {
        const response = await fetch('http://127.0.0.1:3570/v1.0/metadata', {
            signal: AbortSignal.timeout(750),
        });
        const metadata = await response.json();
        const subscriptions = metadata.subscriptions || [];
        const name = id === edge ? publisher : receiver;
        if (metadata.id !== id || !metadata.components.some(c => c.type === 'pubsub.redis' && c.name === name)) {
            return false;
        }
        if (id === edge) return subscriptions.length === 0;
        return subscriptions.length === 1 && subscriptions[0].topic === topic &&
            subscriptions[0].pubsubname === receiver;
    } catch {
        return false;
    }
}

async function stop(child) {
    assert.ok(children.has(child));
    child.kill('SIGTERM');
    return child.done;
}

function test(name) {
    return start('/usr/bin/dotnet', [
        '/lab/linux/Intelliman.Server.Tests.dll', '--results-directory', '/tmp/results',
        '--filter', 'FullyQualifiedName~IsolatedRelay' + name, '--minimum-expected-tests', '1',
        '--no-progress',
    ]);
}

function verifyBacklog(previous) {
    const stream = query('XRANGE', topic, '-', '+');
    assert.equal(stream.length, previous ? 4 : 3);
    const ids = new Set();
    for (const [, fields] of stream) {
        assert.ok(fields.includes('data'));
        const body = JSON.parse(fields[fields.indexOf('data') + 1]);
        assert.equal(body.specversion, '1.0');
        assert.equal(body.topic, topic);
        assert.equal(body.source, edge);
        assert.equal(body.pubsubname, publisher);
        assert.equal(body.type, 'com.dapr.event.sent');
        assert.equal(body.data.configurationVersion, 'lab-v1');
        assert.ok(body.data.jobId);
        ids.add(body.data.jobId);
        assert.deepEqual(body.data.destinations.map(d => d.destinationId), ['north', 'south']);
        assert.ok(!JSON.stringify(body.data).includes('@g.us'));
    }
    assert.equal(ids.size, stream.length);
    if (previous) {
        assert.deepEqual(stream.slice(0, 3), previous);
        assert.ok(verifyQueue(1));
    } else {
        assert.deepEqual(query('XINFO', 'GROUPS', topic), []);
    }
    return stream;
}

function verifyQueue(lag) {
    const groups = query('XINFO', 'GROUPS', topic);
    return groups.length === 1 && groups[0].name === sender &&
        groups[0].lag === lag && groups[0].pending === 0;
}

const mount = '/tmp/synthetic-sender';
const session = mount + '/noweb/default';

function seed() {
    fs.mkdirSync(mount);
    fs.mkdirSync(mount + '/noweb');
    fs.mkdirSync(session);
    fs.writeFileSync(session + '/.waha.session.config.json', '{}', { flag: 'wx' });
    fs.writeFileSync(session + '/creds.json', 'synthetic-marker', { flag: 'wx' });
}

function storedSession() {
    assert.deepEqual(fs.readdirSync(mount), ['noweb']);
    assert.deepEqual(fs.readdirSync(mount + '/noweb'), ['default']);
    assert.deepEqual(fs.readdirSync(session).sort(), ['.waha.session.config.json', 'creds.json']);
    return fs.readdirSync(session).sort().map(name => {
        const file = session + '/' + name;
        assert.ok(fs.lstatSync(file).isFile());
        return [name, fs.statSync(file).ino, fs.readFileSync(file, 'utf8')];
    });
}

async function dispatch(cycle, sessionFiles) {
    const resumed = cycle === 'resumed';
    const folder = '/tmp/' + cycle + '/';
    fs.mkdirSync(folder);
    stage = 'Dispatcher startup';
    assert.deepEqual(storedSession(), sessionFiles);
    const guard = start('/lab/node', ['/lab/relay-guard.cjs', cycle]);
    await wait(guard, () => fs.existsSync(folder + 'guard.up'));
    const app = test(resumed ? 'NextDispatch' : 'Dispatch');
    await wait(app, () => fs.existsSync(folder + 'dispatch.up'));
    stage = 'Dispatcher subscription';
    const consumer = sidecar(sender);
    await wait(consumer, () => ready(sender));
    stage = 'receipts and broker settlement';
    await wait(app, () => verifyQueue(0));
    await stop(consumer);
    assert.ok(verifyQueue(0));
    const witness = fs.readFileSync(folder + 'witness', 'utf8');
    assert.deepEqual(fs.readdirSync(mount + '/owner'), [witness]);
    stage = 'sender shutdown';
    assert.equal(await stop(guard), 0);
    assert.deepEqual(storedSession(), sessionFiles);
    fs.writeFileSync(folder + 'queue-drained', 'ok', { flag: 'wx' });
    assert.equal(await app.done, 0);
    assert.equal(fs.readFileSync(folder + 'dispatch.done', 'utf8'), resumed ? '2' : '8');
    assert.equal(query('EXISTS', 'preprocesspostcommand'), 0);
    return witness;
}

async function check() {
    assert.equal(process.getuid(), 1654);
    stage = 'Edge sign-in';
    assert.equal(await test('SignIn').done, 0);
    assert.equal(fs.readFileSync('/tmp/exchange.done', 'utf8'), '1');
    console.log('PASS Edge SDK used each TEST assertion and scope once against the isolated identity fixture');

    stage = 'Edge storage';
    // The standalone tool must stop before accessing Azure without a projected identity.
    assert.equal(await start('/usr/bin/dotnet', [
        'exec', '--runtimeconfig', '/app/Intelliman.Server.runtimeconfig.json',
        '--depsfile', '/app/Intelliman.Server.deps.json',
        '/app/Intelliman.EdgeStorageCheck.dll', 'TEST', 'inspect', '76136a07ab7043d189a443c1152d1605',
    ]).done, 2);
    assert.equal(await test('Storage').done, 0);
    assert.equal(fs.readFileSync('/tmp/storage.done', 'utf8'), '1');
    console.log('PASS Edge storage check verified two tables and media, preserved conflicts and left no records');

    stage = 'ephemeral Redis';
    const server = start(musl, [...redis, '/lab/redis/redis-server', '--bind', '127.0.0.1',
        '--save', '', '--appendonly', 'no']);
    await wait(server, () => {
        try { return query('PING') === 'PONG'; } catch { return false; }
    });
    assert.equal(query('DBSIZE'), 0);

    stage = 'Edge publisher';
    const producer = sidecar(edge);
    await wait(producer, () => ready(edge));
    for (const name of ['Reader', 'Pages']) {
        stage = name;
        assert.equal(await test(name).done, 0);
        assert.ok(fs.existsSync('/tmp/' + name.toLowerCase() + '.done'));
        assert.equal(query('XLEN', topic), name === 'Reader' ? 2 : 3);
        console.log('PASS', name, 'process exited after emission and storage readback');
    }
    await stop(producer);
    stage = 'broker snapshot';
    const backlog = verifyBacklog();
    console.log('PASS all Edge processes stopped, three distinct CloudEvents waiting, no subscriber');

    seed();
    const sessionFiles = storedSession();
    const first = await dispatch('initial', sessionFiles);
    assert.deepEqual([...children], [server]);
    console.log('PASS HTTP guard rejected unauthenticated access and accepted eight simulated posts');
    console.log('PASS eight simulated calls across two destinations with exact text, photos and first-image captions');
    console.log('PASS first Dispatcher and guard exited, ownership released and synthetic session unchanged');

    stage = 'Pages restart';
    const next = sidecar(edge);
    await wait(next, () => ready(edge));
    assert.equal(await test('NextPage').done, 0);
    assert.equal(fs.readFileSync('/tmp/nextpage.done', 'utf8'), '1');
    await stop(next);
    stage = 'broker snapshot';
    verifyBacklog(backlog);
    assert.deepEqual([...children], [server]);
    console.log('PASS restarted Pages advanced stored progress, skipped the known album and queued one fresh photo');

    const second = await dispatch('resumed', sessionFiles);
    assert.notEqual(second, first);
    assert.deepEqual([...children], [server]);
    assert.ok(verifyQueue(0));
    console.log('PASS new Dispatcher claimed the same session and sent only the fresh photo to both simulated destinations');
    await stop(server);
    console.log('PASS zero pending commands, zero lag and no preprocessing');
}

setTimeout(fail, 210_000).unref();
check().catch(fail);
