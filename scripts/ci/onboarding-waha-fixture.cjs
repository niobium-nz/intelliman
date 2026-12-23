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
async function call(path, method = 'GET', body, authorized = true, timeout = 5000) {
    return fetch(root + path, {
        redirect: 'error', method, signal: AbortSignal.timeout(timeout),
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
    const catalogOwner = process.env.IM171_CATALOG_OWNER === '1';
    const runtimePattern = catalogOwner ? /^intelliman-onboarding-waha\.[A-Za-z0-9]{6}$/ : /^intelliman-onboarding-waha\.[A-Za-z0-9]{8}$/;
    const roots = fs.readdirSync('/tmp').filter(name => runtimePattern.test(name));
    assert.equal(roots.length, 1);
    const working = '/tmp/' + roots[0];
    const auth = '/mnt/onboarding/noweb';
    assert.equal(fs.realpathSync(working + '/noweb'), auth);
    assert.ok(fs.statSync(working + '/metadata/waha.sqlite3').isFile());
    assert.deepEqual(fs.readdirSync('/mnt/onboarding').sort(), catalogOwner ? ['noweb', 'owner'] : ['noweb']);
    if (catalogOwner) assert.equal(fs.readdirSync('/mnt/onboarding/owner').filter(name => !name.startsWith('.check-')).length, 1);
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
        // Exercise the real manager start/stop path, not only an already
        // stopped configuration. This disposable container has no network,
        // no saved auth credentials and no QR retrieval or send operation.
        const name = slots[0];
        const other = slots[1];
        const session = '/api/sessions/' + name;
        let t = performance.now();
        const started = await call(session + '/start', 'POST', undefined, true, 40000);
        assert.ok(started.ok, 'Unlinked slot start not accepted');
        const startup = await started.json();
        assert.equal(startup.name, name);
        assert.ok(['STARTING', 'FAILED', 'SCAN_QR_CODE'].includes(startup.status), 'Unexpected start state');
        assert.equal(startup.me ?? null, null);
        console.info('No-account start: %s, HTTP %d, %d ms.', startup.status, started.status, Math.round(performance.now() - t));
        checked(await (await call('/api/sessions/' + other)).json(), other);
        t = performance.now();
        const stopped = await call(session + '/stop', 'POST', undefined, true, 40000);
        console.info('No-account stop: HTTP %d, %d ms.', stopped.status, Math.round(performance.now() - t));
        // A timeout does not justify retrying the write. Inspect both slots.
        // It still fails the fixture, even if later state eventually settles.
        const deadline = performance.now() + 45000;
        let observed;
        do {
            const current = await call(session);
            if (current.ok) {
                observed = await current.json();
                if (observed.status === 'STOPPED') break;
            }
            await delay(500);
        } while (performance.now() < deadline);
        assert.equal(observed?.status, 'STOPPED', 'Named slot did not settle to Stopped');
        checked(observed, name);
        checked(await (await call('/api/sessions/' + other)).json(), other);
        assert.ok(stopped.ok, 'Named stop returned a failure despite eventual reconciliation');
        console.info('Both independent slot readbacks Stopped; no identity or QR accessed.');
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
