// IM-111 (#17). Run the Release host against a disposable loopback OTLP receiver.
'use strict';
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {randomBytes} = require('node:crypto');
const {once} = require('node:events');
const {mkdtemp, rm} = require('node:fs/promises');
const {createServer} = require('node:http');
const {tmpdir} = require('node:os');
const {join, resolve} = require('node:path');
const {test} = require('node:test');
const {setTimeout: sleep} = require('node:timers/promises');

const app = resolve(__dirname, '../../src/Intelliman.Server/bin/Release/net10.0/Intelliman.Server.dll');
const local = '127.0.0.1';
const signals = ['/v1/logs', '/v1/metrics', '/v1/traces'];
const marker = () => randomBytes(24).toString('hex');

async function collector(batches) {
    const server = createServer((request, response) => {
        if (request.method !== 'POST' || !signals.includes(request.url)
            || request.headers['content-type'] !== 'application/x-protobuf'
            || request.headers['content-encoding']) {
            request.resume();
            response.writeHead(400).end();
            return;
        }
        const parts = [];
        let size = 0;
        request.on('data', part => {
            size += part.length;
            if (size > 4 * 1024 * 1024) request.destroy();
            else parts.push(part);
        });
        request.on('end', () => {
            batches.push({path: request.url, data: Buffer.concat(parts)});
            response.writeHead(200, {'Content-Type': 'application/x-protobuf'}).end();
        });
    });
    server.listen(0, local);
    await once(server, 'listening');
    return server;
}

function settings(role, service, directory, receiver, group) {
    // Do not inherit exporter credentials, provider settings or host startup hooks.
    return {
        PATH: process.env.PATH, HOME: directory, TMPDIR: directory,
        ASPNETCORE_ENVIRONMENT: 'Development', ASPNETCORE_URLS: 'http://127.0.0.1:0',
        Intelliman__Role: role, Intelliman__Environment: 'TEST', Intelliman__Direct__Enabled: 'true',
        Intelliman__ConfigurationVersion: 'synthetic-v1',
        Intelliman__Storage__Media: 'https://exampletest.blob.core.windows.net',
        ...(role === 'Edge' ? {
            Intelliman__Storage__ApplicationState: 'https://exampletest.table.core.windows.net',
            Intelliman__Watchers__FacebookPage__Enabled: 'true',
            Intelliman__Watchers__FacebookPage__Polling__Enabled: 'false',
            Intelliman__Routes__FacebookPage__pages__SourceId: 'example',
            Intelliman__Routes__FacebookPage__pages__Destinations__0: 'north'
        } : {
            Intelliman__WhatsApp__AccountAlias: 'sender',
            Intelliman__Destinations__north__GroupId: group,
            Intelliman__WhatsApp__Runtime__Enabled: 'false', Intelliman__Dispatch__Enabled: 'false'
        }),
        OTEL_SERVICE_NAME: service, OTEL_EXPORTER_OTLP_ENDPOINT: 'http://127.0.0.1:' + receiver.address().port,
        OTEL_EXPORTER_OTLP_PROTOCOL: 'http/protobuf', OTEL_METRIC_EXPORT_INTERVAL: '500',
        OTEL_BSP_SCHEDULE_DELAY: '500', OTEL_BLRP_SCHEDULE_DELAY: '500',
        Logging__OpenTelemetry__LogLevel__Default: 'Information',
        'Logging__LogLevel__Microsoft.AspNetCore': 'Warning'
    };
}

// Check uncompressed OTLP wire markers. Keep payloads and child output in memory only.
function observed(batches, service, path, value) {
    return batches.some(b => b.path === path && b.data.includes('service.name')
        && b.data.includes(service) && b.data.includes(value));
}

for (const role of ['Edge', 'Dispatcher']) {
    test(role + ' exports role-specific telemetry without private request values or probe traces', async t => {
        const directory = await mkdtemp(join(tmpdir(), 'intelliman-otlp-'));
        const batches = [];
        const receiver = await collector(batches);
        const service = 'intelliman-test-' + role.toLowerCase() + '-' + marker();
        const group = BigInt('0x' + randomBytes(8).toString('hex')).toString() + '@g.us';
        const authorization = marker();
        const apiKey = marker();
        const host = spawn('dotnet', [app], {
            cwd: directory, env: settings(role, service, directory, receiver, group),
            stdio: ['ignore', 'pipe', 'pipe']
        });
        const closed = once(host, 'close');
        let output = '';
        for (const stream of [host.stdout, host.stderr]) {
            stream.setEncoding('utf8').on('data', text => { output += text; });
        }
        async function stop() {
            if (host.exitCode === null && host.signalCode === null) host.kill('SIGTERM');
            const force = setTimeout(() => host.kill('SIGKILL'), 8000);
            try { await closed; } finally { clearTimeout(force); }
        }
        t.after(async () => {
            try { await stop(); } finally {
                receiver.close();
                receiver.closeAllConnections();
                await rm(directory, {force: true, recursive: true});
            }
        });
        async function wait(check, description) {
            for (let i = 0; i < 150; i++) {
                assert.ok(host.exitCode === null && host.signalCode === null, 'Server exited early.');
                const value = check();
                if (value) return value;
                await sleep(100);
            }
            assert.fail(description);
        }

        const endpoint = await wait(() => output.match(/Now listening on: (http:\/\/127\.0\.0\.1:\d+)/),
            'Server did not report loopback startup.');
        for (const path of ['/alive', '/health', '/scaffold']) {
            const result = await fetch(endpoint[1] + path, {
                headers: {'Authorization': 'Bearer ' + authorization, 'X-Api-Key': apiKey},
                redirect: 'error', signal: AbortSignal.timeout(3000)
            });
            assert.equal(result.status, 200);
            if (path === '/scaffold') {
                const actual = await result.json();
                assert.ok(actual.stage === 'Direct' && actual.role === role && actual.environment === 'TEST'
                    && actual.activeIntegrations.length === 0, 'Unexpected host configuration.');
            } else await result.arrayBuffer();
        }
        await wait(() => observed(batches, service, '/v1/logs', 'intelliman Direct storage'),
            'Missing Direct startup log.');
        await wait(() => observed(batches, service, '/v1/metrics', 'http.server.request.duration'),
            'Missing server request metric.');
        await wait(() => observed(batches, service, '/v1/traces', '/scaffold'),
            'Missing control trace.');
        await stop();
        assert.equal(host.exitCode, 0);
        for (const value of [authorization, apiKey, group]) {
            assert.ok(!output.includes(value) && batches.every(b => !b.data.includes(value)),
                'Synthetic private value reached logs or telemetry.');
        }
        for (const path of ['/alive', '/health']) {
            assert.ok(batches.every(b => b.path !== '/v1/traces' || !b.data.includes(path)),
                'Health probe reached request traces.');
        }
    });
}
