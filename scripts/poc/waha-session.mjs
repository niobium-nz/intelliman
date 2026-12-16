// Run inside the isolated vendor image via waha-local.sh. No QR or send requests.
import assert from 'node:assert/strict';
import {existsSync, readdirSync, writeFileSync} from 'node:fs';
import {setTimeout as delay} from 'node:timers/promises';

const phase = process.argv[2];
const api = 'http://127.0.0.1:3000/api/';
const root = process.env.WAHA_LOCAL_STORE_BASE_DIR || '/app/.sessions';
const metadata = root + '/metadata/';
const sessions = root + '/noweb/';
const headers = {'X-Api-Key': process.env.WAHA_API_KEY, 'Content-Type': 'application/json'};

async function request(path, method = 'GET', body) {
    const response = await fetch(api + path, {
        headers, method, body: JSON.stringify(body), signal: AbortSignal.timeout(5000)
    });
    if (!response.ok) throw new Error(method + ' ' + path + ' failed with ' + response.status);
    return response.json();
}

for (let attempt = 0; ; attempt++) {
    try {
        const version = await request('server/version');
        assert.equal(version.version, '2026.11.1');
        assert.equal(version.engine, 'NOWEB');
        break;
    } catch (error) {
        if (error.cause?.code !== 'ECONNREFUSED' || attempt >= 120) throw error;
        await delay(250);
    }
}
const marker = metadata + 'local-poc-marker';
const config = value => ({metadata: {intelliman: value}, noweb: {store: {enabled: false}}});
if (phase === 'create') {
    assert.equal((await request('sessions?all=true')).length, 0);
    writeFileSync(marker, 'ephemeral', {flag: 'wx'});
    const session = await request('sessions', 'POST', {
        name: 'default', start: false, config: config('initial')
    });
    assert.equal(session.status, 'STOPPED');
    assert.equal(session.config.metadata.intelliman, 'initial');
    await request('sessions/default', 'PUT', {config: config('updated')});
}
const all = await request('sessions?all=true');
assert.equal(all.length, 1);
assert.equal(all[0].name, 'default');
assert.equal(all[0].status, 'STOPPED');
assert.equal(all[0].config.metadata.intelliman, 'updated');
assert.equal(all[0].config.noweb.store.enabled, false);
assert.equal(existsSync(marker), phase !== 'restored');
for (const suffix of ['', '-shm', '-wal']) assert.ok(existsSync(metadata + 'waha.sqlite3' + suffix));
assert.ok(existsSync(sessions + 'default/.waha.session.config.json'));
assert.ok(!readdirSync(sessions, {recursive: true}).some(file => /sqlite|-(wal|shm)$/i.test(file)));
console.log('PASS  NOWEB 2026.11.1 ' + phase + ' — stopped configuration and local SQLite layout');
