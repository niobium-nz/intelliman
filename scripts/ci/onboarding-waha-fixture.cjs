// Run inside the exact network-disabled, unpublished WAHA fixture only.
'use strict';
const assert = require('node:assert/strict');
const {setTimeout: delay} = require('node:timers/promises');
const fs = require('node:fs');
const key = process.env.WAHA_API_KEY;
assert.match(key || '', /^[a-f0-9]{64}$/);
const slots = ['im-01111111111111111111111111111111', 'im-02222222222222222222222222222222'];
const phase = process.argv[2];
assert.ok(['fresh', 'restored'].includes(phase));
const root = 'http://127.0.0.1:3108';
async function call(path, method = 'GET', body, authorized = true) {
    return fetch(root + path, {
        redirect: 'error', method, signal: AbortSignal.timeout(5000),
        headers: {
            ...(authorized ? {'X-Api-Key': key} : {}),
            ...(body === undefined ? {} : {'Content-Type': 'application/json'})
        },
        body: body === undefined ? undefined : JSON.stringify(body)
    });
}
function checked(item, name) {
    assert.equal(item.name, name);
    assert.equal(item.status, 'STOPPED');
    assert.equal(item.config.noweb.store.enabled, false);
    assert.deepEqual(item.config.webhooks, []);
    assert.equal(item.me ?? null, null);
}
(async () => {
    let runtime;
    for (let i = 0; i < 55; i++) {
        try {
            const r = await call('/api/version');
            if (r.ok) { runtime = await r.json(); break; }
        } catch {}
        await delay(500);
    }
    assert.equal(runtime?.version, '2026.11.1');
    assert.equal(runtime?.engine, 'NOWEB');
    const roots = fs.readdirSync('/tmp').filter(name => /^intelliman-onboarding-waha\.[A-Za-z0-9]{8}$/.test(name));
    assert.equal(roots.length, 1);
    const working = '/tmp/' + roots[0];
    const auth = '/mnt/onboarding/noweb';
    assert.equal(fs.realpathSync(working + '/noweb'), auth);
    assert.ok(fs.statSync(working + '/metadata/waha.sqlite3').isFile());
    assert.deepEqual(fs.readdirSync('/mnt/onboarding'), ['noweb']);
    assert.equal(fs.readdirSync(auth).some(name => /^waha\.sqlite3(?:-|$)/.test(name)), false);
    assert.ok([401, 403].includes((await call('/api/sessions?all=true', 'GET', undefined, false)).status));
    assert.equal((await call('/api/sessions/default')).status, 404);
    if (phase === 'fresh') {
        assert.deepEqual(await (await call('/api/sessions?all=true')).json(), []);
        for (const name of slots) {
            assert.equal((await call('/api/sessions/' + name)).status, 404);
            const created = await call('/api/sessions', 'POST',
                {name, start: false, config: {noweb: {store: {enabled: false}}, webhooks: []}});
            assert.equal(created.status, 201);
            checked(await created.json(), name);
        }
    }
    for (const slot of slots) assert.ok(fs.statSync(auth + '/' + slot).isDirectory());
    const list = await (await call('/api/sessions?all=true')).json();
    assert.deepEqual(list.map(item => item.name).sort(), slots);
    for (const name of slots) {
        const record = await call('/api/sessions/' + name);
        assert.equal(record.status, 200);
        checked(await record.json(), name);
    }
})().catch(error => {
    console.error(error);
    process.exitCode = 1;
});
