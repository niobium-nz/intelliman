'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const senderWebVersion = require('./sender-version.cjs');
const baseline = '2.3000.1059572155';

test('read only the fixed public endpoint, without credentials or redirects', async () => {
    let calls = 0;
    const version = await senderWebVersion(async (url, options) => {
        calls++;
        assert.equal(url, 'https://web.whatsapp.com/sw.js');
        assert.equal(options.credentials, 'omit');
        assert.equal(options.redirect, 'error');
        assert.equal(options.cache, 'no-store');
        assert.equal(options.headers, undefined);
        assert.ok(options.signal instanceof AbortSignal);
        return new Response('{"client_revision":1059572201,"server_revision":1059572202}');
    });
    assert.equal(calls, 1);
    assert.equal(version, '2.3000.1059572201');
    const escaped = '{\\"client_revision\\": 1059572203}';
    assert.equal(await senderWebVersion(async () => new Response(escaped)), '2.3000.1059572203');
});

test('use the baseline on network failure, timeout, redirects and oversized responses', async () => {
    const fresh = '{"client_revision":1059572201}';
    for (const request of [
        async () => { throw new Error('private'); },
        async () => { throw new DOMException('timeout', 'TimeoutError'); },
        async () => new Response(fresh, {status: 302}),
        async () => new Response(fresh, {status: 503}),
        async () => new Response(' '.repeat(256 * 1024) + fresh)
    ]) assert.equal(await senderWebVersion(request), baseline);
});

test('ignore downgrades, ambiguous versions and values outside the supported format', async () => {
    for (const body of [
        '', '{"client_revision":1059190106}', '{"client_revision":10595722010}',
        '{"client_revision":"1059572201"}', '{"client_revision":1059572201.1}',
        '{"client_revision":1059572201,"client_revision":1059572202}', '{"server_revision":1059572201}',
        '{"client_revision":2059572201}', '{"client_revision":1059572201x}'
    ]) assert.equal(await senderWebVersion(async () => new Response(body)), baseline);
});
