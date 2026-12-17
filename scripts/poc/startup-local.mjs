// IM-102/103. Only the local lab shell launches this in an isolated Linux container.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {randomBytes, randomUUID} from 'node:crypto';
import {mkdir, writeFile} from 'node:fs/promises';
import {createServer} from 'node:http';
import {networkInterfaces} from 'node:os';
import {createInterface} from 'node:readline';
import {setTimeout as delay} from 'node:timers/promises';

const [jobId, role, mode] = process.argv.slice(2);
const direct = mode === 'direct';
const trialKey = process.env.INTELLIMAN_TRIAL_KEY;
delete process.env.INTELLIMAN_TRIAL_KEY;
const topic = 'dispatchpostcommand';
const id = direct && role === 'dispatcher' ? 'intelliman-sender-test' : 'intelliman-' + role + '-test';
const bus = id + '-bus';
const dapr = 'http://127.0.0.1:3500/v1.0';
const host = 'http://127.0.0.1:8080';
const data = direct ? {
    schemaVersion: 1, jobId, routeId: 'direct-test', configurationVersion: 'poc-v1',
    post: {sourceId: 'synthetic', providerPostId: jobId.replaceAll('-', ''), text: 'Intelliman TEST · ' + jobId + '\nKia ora 🌿'},
    destinations: [{destinationId: 'selected-test-group'}]
} : {
    schemaVersion: 1, jobId, routeId: 'startup-only', configurationVersion: 'poc-v1',
    post: {sourceId: 'synthetic', providerPostId: jobId.replaceAll('-', ''), text: 'F05 startup wait'},
    destinations: [{destinationId: 'no-send'}]
};
const post = value => ({method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(value)});
const children = [];
let step = 'isolation';

function start(path, args, settings = {}) {
    const child = spawn(path, args, {env: {...process.env, ...settings}, stdio: ['ignore', 'pipe', 'ignore']});
    children.push(child);
    return child;
}

async function until(check) {
    for (let i = 0; i < 200; i++) {
        assert(children.every(child => child.exitCode === null));
        if (await check()) return;
        await delay(100);
    }
    throw new Error('Timed out');
}

async function sidecar(subscriber) {
    step = role + ' Dapr startup';
    await mkdir('/tmp/components');
    const publish = subscriber ? '' : topic;
    const subscribe = subscriber ? topic : '';
    await writeFile('/tmp/components/bus.yaml', `apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: ${bus}
spec:
  type: pubsub.redis
  version: v1
  metadata:
  - name: redisHost
    value: "127.0.0.1:6379"
  - name: publishingScopes
    value: "${id}=${publish}"
  - name: subscriptionScopes
    value: "${id}=${subscribe}"
scopes:
- ${id}
`);
    start('/opt/daprd', ['--app-id', id, '--resources-path', '/tmp/components',
        '--dapr-listen-addresses', '127.0.0.1', '--enable-metrics=false',
        ...(subscriber ? ['--app-port', '8080'] : [])]).stdout.resume();
    await until(async () => {
        const response = await fetch(dapr + '/metadata').catch(() => null);
        if (!response?.ok) return false;
        const result = await response.json();
        return result.id === id && result.components?.length === 1 && result.components[0].name === bus
            && JSON.stringify((result.subscriptions ?? []).map(s => s.topic)) === JSON.stringify(subscriber ? [topic] : []);
    });
}

async function directDispatcher() {
    step = 'Direct Dispatcher startup';
    assert.match(trialKey || '', /^[0-9a-f]{64}$/);
    const server = start('dotnet', ['/app/Intelliman.Server.dll'], {
        Intelliman__Role: 'Dispatcher', Intelliman__Environment: 'TEST', Intelliman__DirectProbe__RunId: jobId,
        Intelliman__DirectProbe__Key: trialKey, ASPNETCORE_URLS: host, DOTNET_EnableDiagnostics: '0'
    });
    const receipts = [];
    const waits = [];
    const observations = [];
    const decisions = [];
    const handoffs = [];
    createInterface({input: server.stdout}).on('line', line => {
        if (line.includes('synthetic-lock-token')) observations.push('unexpected');
        const wait = line.match(/F05 Direct startup WORKING after (\d+) ms/);
        if (wait) waits.push(Number(wait[1]));
        if (line.includes('F05 Direct callback ' + jobId)) {
            const report = line.match(/reported delivery (unknown|\d+) initial lock remaining (unknown|-?\d+) ms/);
            if (report) observations.push(report.slice(1));
        }
        if (line.includes('F05 Direct handoff ' + jobId + ' confirmed ')) {
            receipts.push(/confirmed True/i.test(line));
            handoffs.push(Number(line.match(/after (\d+) ms/)?.[1]));
        }
        if (line.includes('F05 Direct decision ' + jobId)) {
            const decision = line.match(/(SUCCESS|RETRY) after (\d+) ms/);
            if (decision) decisions.push([decision[1], Number(decision[2])]);
        }
    });
    await sidecar(true);
    step = 'one matching receipt';
    await until(() => decisions.length > 0);
    assert.deepEqual(receipts, [true]);
    assert.equal(waits.length, 1);
    assert(waits[0] >= 1000 && waits[0] < 30000);
    console.log('PASS single queued Direct callback. Startup wait', waits[0], 'ms');
    step = 'synthetic metadata through Redis and Dapr';
    assert.equal(observations.length, 1);
    assert.equal(observations[0][0], '2');
    const remaining = Number(observations[0][1]);
    assert(remaining > 0 && remaining <= 60000);
    assert.equal(decisions[0][0], 'SUCCESS');
    assert(handoffs[0] >= 0 && decisions[0][1] >= waits[0] + handoffs[0]);
    console.log('PASS synthetic delivery 2. Initial lock remaining', remaining, 'ms. Handoff',
        handoffs[0], 'ms. Decision', decisions[0][1], 'ms.');
    step = 'loopback duplicate control';
    const response = await fetch(host + '/poc/receive', post({specversion: '1.0', id: randomUUID(),
        source: 'intelliman-probe-test', type: 'com.dapr.event.sent', pubsubname:'intelliman-probe-test-bus', topic, data}));
    assert.equal((await response.json()).status, 'RETRY');
    await until(() => decisions.length >= 2);
    assert.deepEqual(receipts, [true, false]);
    assert.equal(decisions[1][0], 'RETRY');
    assert.equal(observations.length, 2);
    assert.deepEqual(observations[1], ['unknown', 'unknown']);
    assert.equal((await fetch(host + '/operator/whatsapp/sender/status')).status, 404);
    console.log('PASS duplicate control did not acknowledge a second submission. No operator route.');
}

async function dispatcher() {
    step = 'synthetic session';
    const key = randomBytes(32).toString('hex');
    const access = randomBytes(32).toString('hex');
    let reads = 0, state = 'STARTING', unexpected = false, stallAt = Infinity, interrupted = false;
    const session = createServer((request, response) => {
        if (request.url !== '/api/sessions/default' || request.method !== 'GET' || request.headers['x-api-key'] !== key) {
            unexpected = true;
            return response.writeHead(403).end();
        }
        reads++;
        if (reads === 1) return response.writeHead(503).end();
        if (performance.now() >= stallAt) {
            // The individual four-second HTTP timeout would overrun the callback budget.
            response.once('close', () => { interrupted = true; });
            return;
        }
        response.writeHead(200, {'Content-Type': 'application/json'});
        response.end(JSON.stringify({name: 'default', status: state}));
    });
    await new Promise(resolve => session.listen(3000, '127.0.0.1', resolve));
    const server = start('dotnet', ['/app/Intelliman.Server.dll'], {
        Intelliman__Role: 'Dispatcher', Intelliman__Environment: 'TEST', Intelliman__StartupProbeRunId: jobId,
        Intelliman__OperatorProbe__Enabled: 'true', Intelliman__OperatorProbe__AccessToken: access,
        Intelliman__OperatorProbe__WahaKey: key, ASPNETCORE_URLS: host, DOTNET_EnableDiagnostics: '0'
    });
    const receipts = [];
    createInterface({input: server.stdout}).on('line', line => {
        const receipt = line.match(/F05 no-send startup (WORKING|SCAN_QR_CODE|FAILED|timeout) after (\d+) ms/);
        if (receipt) receipts.push({status: receipt[1], elapsed: Number(receipt[2])});
    });
    await sidecar(true);
    step = 'wait through handoff';
    await until(() => reads >= 3);
    assert.equal((await fetch(host + '/health')).status, 200);
    assert.equal((await fetch(host + '/operator/whatsapp/sender/qr')).status, 403);
    const status = await fetch(host + '/operator/whatsapp/sender/status', {headers: {Authorization: 'Bearer ' + access}});
    assert.equal((await status.json()).status, 'STARTING');
    assert.equal(receipts.length, 0);
    state = 'WORKING';
    await until(() => receipts.length === 1);
    assert.equal(receipts[0].status, 'WORKING');
    assert(receipts[0].elapsed >= 1000 && receipts[0].elapsed < 30000);
    console.log('PASS one queued callback waited', receipts[0].elapsed, 'ms. Health and private status available.');

    // Exercise failure responses directly on loopback, never queue retries.
    for (const input of ['SCAN_QR_CODE', 'FAILED', 'STARTING']) {
        step = input;
        state = input;
        if (input === 'STARTING') stallAt = performance.now() + 27500;
        const count = reads;
        const total = receipts.length;
        const response = await fetch(host + '/poc/receive', post({specversion: '1.0', id: randomUUID(),
            source: 'intelliman-probe-test', type: 'com.dapr.event.sent', pubsubname: 'intelliman-probe-test-bus', topic, data}));
        assert.equal(response.status, 200);
        assert.equal((await response.json()).status, 'RETRY');
        await until(() => receipts.length === total + 1);
        const receipt = receipts.at(-1);
        if (input === 'STARTING') {
            assert.equal(receipt.status, 'timeout');
            assert(receipt.elapsed >= 29900 && receipt.elapsed < 35000);
            await until(() => interrupted);
            console.log('PASS deadline cancelled the stalled HTTP read');
        } else {
            assert.equal(reads, count + 1);
            assert.equal(receipt.status, input);
        }
        console.log('PASS', receipt.status, 'returned RETRY after', receipt.elapsed, 'ms');
    }
    assert.equal(unexpected, false);
    assert.equal(receipts.length, 4);
    session.close();
}

try {
    assert.equal(process.getuid(), 1654);
    assert.equal(process.versions.node.split('.')[0], '24');
    assert(networkInterfaces().lo && Object.values(networkInterfaces()).flat().every(i => i.internal));
    assert.match(jobId, /^[0-9a-f-]{36}$/);
    assert(['startup','direct'].includes(mode));
    if (role === 'probe') {
        await sidecar(false);
        step = 'Direct publication';
        const url = new URL(dapr + '/publish/' + bus + '/' + topic);
        if (direct) {
            // Redis carries a synthetic metadata map. Dapr strips the outer "metadata." query prefix.
            // Deliberately report 2 on the only input so the test cannot pass by counting callbacks.
            url.searchParams.set('metadata.metadata.DeliveryCount', '2');
            url.searchParams.set('metadata.metadata.LockedUntilUtc', new Date(Date.now() + 60000).toUTCString());
            url.searchParams.set('metadata.metadata.LockToken', 'synthetic-lock-token');
        }
        assert.equal((await fetch(url, post(data))).status, 204);
    } else {
        assert.equal(role, 'dispatcher');
        if (direct) await directDispatcher();
        else await dispatcher();
    }
} catch {
    console.error('Local startup lab failed at', step);
    process.exitCode = 1;
} finally {
    for (const child of children) child.kill('SIGKILL');
    process.exit(process.exitCode ?? 0);
}
