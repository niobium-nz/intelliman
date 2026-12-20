// IM-111 (#17). Only inside a network-disabled throwaway Linux container.
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const https = require('node:https');
const http = require('node:http');
const { spawn } = require('node:child_process');
const { once } = require('node:events');

assert.deepEqual(fs.readdirSync('/sys/class/net'), ['lo']);
const model = JSON.parse(fs.readFileSync('/input/TestStorageJob.json'));
const trial = 'a3333333333343338000000000000030';
const client = '22222222-2222-4222-8222-222222222222';
const env = {
    PATH: '/usr/bin:/bin', HOME: '/tmp', DOTNET_SYSTEM_GLOBALIZATION_INVARIANT: '1',
    SSL_CERT_FILE: '/tmp/storage-test.crt', NO_PROXY: '*',
    CONTAINER_APP_JOB_NAME: 'intelliman-storage-test',
    IDENTITY_ENDPOINT: 'http://127.0.0.1:7082/msi/token',
    IDENTITY_HEADER: 'synthetic',
};
const release = JSON.parse(fs.readFileSync('/input/direct-release.json'));

function checkModel(model) {
    assert.deepEqual(model.parameters.operation.allowedValues, ['verify', 'inspect', 'page', 'inspect-page']);
    const [job] = model.resources;
    assert.equal(model.resources.length, 1);
    assert.equal(job.type, 'Microsoft.App/jobs');
    assert.equal(job.name, env.CONTAINER_APP_JOB_NAME);
    assert.equal(job.apiVersion, '2025-07-01');
    assert.equal(job.location, 'westus2');
    assert.deepEqual(Object.keys(job.properties).sort(), ['configuration', 'environmentId', 'template', 'workloadProfileName']);
    assert.equal(job.properties.environmentId, "[resourceId('Microsoft.App/managedEnvironments', 'intelliman-aca-test')]");
    assert.equal(job.properties.workloadProfileName, 'Consumption');
    assert.equal(job.identity.type, 'UserAssigned');
    assert.deepEqual(Object.keys(job.identity.userAssignedIdentities), [
        "[format('{0}', resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', 'intelliman-edge-storage-test-identity'))]",
    ]);
    assert.deepEqual(job.properties.configuration, {
        triggerType: 'Manual', replicaTimeout: 120, replicaRetryLimit: 0,
        manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 },
    });
    assert.deepEqual(Object.keys(job.properties.template), ['containers']);
    const [container] = job.properties.template.containers;
    assert.equal(job.properties.template.containers.length, 1);
    assert.deepEqual(Object.keys(container).sort(), ['args', 'command', 'image', 'name', 'resources']);
    assert.equal(container.name, 'probe');
    assert.deepEqual(container.resources, { cpu: "[json('0.25')]", memory: '0.5Gi' });
    assert.equal(model.variables.release, "[variables('$fxv#0')]");
    assert.deepEqual(model.variables['$fxv#0'], release);
    assert.deepEqual(container.command, ['/bin/bash']);
    assert.equal(container.image, "[variables('release').image]");
    assert.deepEqual(container.args, [
        '-c', "[variables('script')]", 'storage-test', "[variables('probe')]", "[variables('digest')]",
        "[parameters('operation')]", "[parameters('trial')]",
        "[reference(resourceId('Microsoft.ManagedIdentity/userAssignedIdentities', 'intelliman-edge-storage-test-identity'), '2024-11-30').clientId]",
    ]);
}

checkModel(model);
for (const mutate of [
    m => m.resources[0].properties.environmentId = 'other',
    m => m.resources[0].properties.template.containers[0].env = [{ name: 'EXTRA', value: 'unexpected' }],
    m => m.variables['$fxv#0'].image = 'other',
]) {
    const modified = structuredClone(model);
    mutate(modified);
    assert.throws(() => checkModel(modified), assert.AssertionError);
}

function albumBlob(png) {
    const image = Buffer.from(png, 'base64');
    const data = Buffer.from('tEXtTrial\0' + trial);
    const crc = Buffer.alloc(4);
    crc.writeUInt32BE(require('node:zlib').crc32(data));
    const bytes = Buffer.concat([
        image.subarray(0, -12), Buffer.from([0, 0, 0, data.length - 4]), data, crc, image.subarray(-12),
    ]);
    return ['/intelliman-media/direct/v1/' + digest(bytes), bytes];
}

const digest = data => require('node:crypto').createHash('sha256').update(data).digest('hex');
const album = new Map([
    albumBlob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC'),
    albumBlob('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNgYPgPAAEDAQAIicLsAAAAAElFTkSuQmCC'),
]);
const pageWrites = [];
let page = false;

const rows = new Map();
let calls = 0, auth = 0, writes = 0;
let fault = '';

const msi = http.createServer((req, res) => {
    const url = new URL(req.url, 'http://localhost');
    assert.equal(url.searchParams.get('client_id'), client);
    assert.equal(req.headers['x-identity-header'], env.IDENTITY_HEADER);
    assert.equal(url.searchParams.get('resource').replace(/\/$/, ''), 'https://storage.azure.com');
    auth++;
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({
        token_type: 'Bearer', access_token: 'synthetic-only', client_id: client,
        resource: 'https://storage.azure.com/', expires_on: String(Math.floor(Date.now() / 1000) + 3600),
    }));
});

const storage = https.createServer({
    key: fs.readFileSync('/input/key'), cert: fs.readFileSync('/input/cert'),
}, async (req, res) => {
    assert.equal(req.headers.authorization, 'Bearer synthetic-only');
    const table = req.headers.host === 'intellimanstdtest.table.core.windows.net';
    const path = decodeURIComponent(req.url.split('?')[0]);
    const key = table ? path.split('(')[0] : path;
    const verb = req.method;
    const partition = (page ? '2-' : '') + 'TEST_EDGE_' + trial;
    const rowKey = page ? (key === '/SourceObservations' ? digest('album') : 'latest') : 'probe';
    if (table) {
        assert.ok(['/FacebookPollProgress', '/SourceObservations'].includes(key));
        if (verb !== 'POST') assert.equal(path, key + "(PartitionKey='" + partition + "',RowKey='" + rowKey + "')");
    } else {
        assert.equal(req.headers.host, 'intellimanstdtest.blob.core.windows.net');
        if (page) assert.ok(album.has(key), key);
        else assert.equal(key, '/intelliman-media/TEST_EDGE_' + trial + '/probe');
    }
    const bytes = [];
    for await (const chunk of req) bytes.push(chunk);
    const body = Buffer.concat(bytes);
    calls++;
    const row = rows.get(key);
    if (verb === 'GET' || verb === 'HEAD') {
        if (!row) {
            if (table) {
                const code = 'ResourceNotFound';
                res.writeHead(404, { 'x-ms-error-code': code, 'Content-Type': 'application/json' });
                res.end(JSON.stringify({ 'odata.error': { code, message: { value: 'missing' } } }));
            } else {
                res.writeHead(404, 'The specified blob does not exist.', {
                    'x-ms-error-code': 'BlobNotFound', 'x-ms-version': '2024-11-04',
                    'x-ms-request-id': trial, 'Content-Length': 0,
                });
                res.end();
            }
            return;
        }
        if (!table && verb === 'GET') assert.equal(req.headers['if-match'], row.etag);
        res.writeHead(200, {
            'ETag': fault === 'changed' && table ? 'W/"changed"' : row.etag, 'Content-Type': table ? 'application/json' : 'application/octet-stream',
            'Content-Length': row.body.length, 'Last-Modified': new Date().toUTCString(),
        });
        const corrupted = fault === 'media' && !table && verb === 'GET';
        res.end(corrupted ? Buffer.alloc(row.body.length) : row.body);
        return;
    }
    writes++;
    if (page) pageWrites.push(verb + ' ' + key);
    if (verb === 'DELETE') {
        assert.ok(row);
        assert.equal(req.headers['if-match'], row.etag);
        if (fault === 'etag') {
            res.writeHead(412);
        } else {
            rows.delete(key);
            res.writeHead(table ? 204 : 202);
        }
        res.end();
        return;
    }
    if (page && table && verb === 'PATCH') {
        assert.equal(key, '/FacebookPollProgress');
        assert.equal(req.headers['if-match'], row.etag);
    } else {
        assert.equal(verb, table ? 'POST' : 'PUT');
        assert.equal(row, undefined);
    }
    const etag = (table ? 'W/' : '') + '"test' + calls + '"';
    if (table) {
        const entity = JSON.parse(body);
        assert.equal(entity.PartitionKey, partition);
        assert.equal(entity.RowKey, rowKey);
        if (!page) assert.equal(entity.Marker.length, 32);
        rows.set(key, { body: Buffer.from(JSON.stringify({ ...entity, 'odata.etag': etag })), etag });
    } else {
        assert.equal(req.headers['if-none-match'], '*');
        if (page) assert.deepEqual(body, album.get(key));
        else assert.equal(body.length, 32);
        rows.set(key, { body, etag });
    }
    if (fault === 'unknown' || (fault === 'lost-update' && verb === 'PATCH')) {
        req.socket.destroy();
        return;
    }
    res.writeHead(table ? 204 : 201, { ETag: etag, 'Last-Modified': new Date().toUTCString() });
    res.end();
});

async function run(action, expected, settings = env, digest = model.variables.digest, runId = trial) {
    const args = ['-c', model.variables.script, 'storage-test', model.variables.probe, digest, action, runId, client];
    const sub = spawn('/bin/bash', args, {
        uid: 1654, gid: 1654, cwd: '/tmp', env: settings, stdio: ['ignore', 'pipe', 'pipe'], timeout: 30000,
    });
    let output = '';
    for (const stream of [sub.stdout, sub.stderr]) stream.on('data', chunk => output += chunk);
    const [code] = await once(sub, 'close');
    assert.equal(code, expected, 'Unexpected exit for ' + action + ' (' + fault + ')');
    if (code === 0) assert.equal(output.trim(), 'PASS TEST storage ' + action);
}

async function main() {
    fs.copyFileSync('/input/cert', env.SSL_CERT_FILE, fs.constants.COPYFILE_EXCL);
    fs.chmodSync(env.SSL_CERT_FILE, 0o444);
    await Promise.all([
        once(msi.listen(7082, '127.0.0.1'), 'listening'),
        once(storage.listen(443, '127.0.0.1'), 'listening'),
    ]);
    await run('verify', 2, { ...env, CONTAINER_APP_JOB_NAME: 'other' });
    await run('verify', 1, env, '0'.repeat(64));
    await run('invalid', 2);
    await run('verify', 2, env, model.variables.digest, trial.toUpperCase());
    assert.equal(auth, 0);
    await run('verify', 0);
    assert.equal(writes, 6);
    assert.equal(rows.size, 0);
    await run('inspect', 0);
    assert.equal(writes, 6);
    assert.equal(calls, 18);

    // Refused cleanup and an insert that succeeded but lost its response must
    // both preserve the record. A subsequent inspection cannot replay a write.
    fault = 'etag';
    await run('verify', 2);
    assert.equal(writes, 8);
    assert.equal(rows.size, 1);
    await run('inspect', 3);
    assert.equal(writes, 8);
    rows.clear();
    fault = 'unknown';
    await run('verify', 2);
    assert.equal(writes, 9);
    assert.equal(rows.size, 1);
    await run('inspect', 3);
    assert.equal(writes, 9);
    assert.equal(auth, 6);
    rows.clear();
    page = true;
    fault = '';
    await run('page', 0);
    assert.equal(rows.size, 0);
    assert.deepEqual(pageWrites, [
        ...[...album.keys()].map(name => 'PUT ' + name),
        'POST /SourceObservations', 'POST /FacebookPollProgress', 'PATCH /FacebookPollProgress',
        'DELETE /FacebookPollProgress', 'DELETE /SourceObservations',
        ...[...album.keys()].map(name => 'DELETE ' + name),
    ]);
    await run('inspect-page', 0);
    assert.equal(pageWrites.length, 9);
    fault = 'unknown';
    await run('page', 2);
    assert.equal(rows.size, 1);
    await run('inspect-page', 3);
    await run('page', 3);
    assert.equal(pageWrites.length, 10);
    rows.clear();
    fault = 'etag';
    await run('page', 2);
    assert.equal(rows.size, 4);
    await run('inspect-page', 3);
    assert.equal(pageWrites.length, 16);
    for (const [name, count] of [['changed', 4], ['media', 5], ['lost-update', 5]]) {
        fault = name;
        rows.clear();
        pageWrites.length = 0;
        await run('page', 2);
        assert.equal(rows.size, 4);
        await run('inspect-page', 3);
        assert.equal(pageWrites.length, count);
        assert.ok(pageWrites.every(operation => !operation.startsWith('DELETE')));
    }

    console.log('PASS isolated TEST storage job, managed identity, conditional cleanup and uncertain writes');
}

main().then(() => process.exit(0), error => {
    console.error(error);
    process.exit(1);
});
