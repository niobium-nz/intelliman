// Adapter for one explicitly selected, previously linked catalog slot.
// Keep the existing dispatch protocol and legacy default-session guard unchanged.
'use strict';
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const slotPattern = /^im-[a-f0-9]{32}$/;
const fingerprintPattern = /^[a-f0-9]{64}$/;
const accountPattern = /^[0-9]{1,32}@(c\.us|s\.whatsapp\.net|lid)$/;
const states = ['WORKING', 'STARTING', 'FAILED', 'STOPPED', 'SCAN_QR_CODE'];
const statusPath = '/api/sessions/default';

function normalizeIdentity(data) {
    assert.ok(data && typeof data.id === 'string' && accountPattern.test(data.id));
    const value = data.id.replace(/@s\.whatsapp\.net$/, '@c.us');
    assert.ok(data.lid == null || typeof data.lid === 'string' && /^[0-9]{1,32}@lid$/.test(data.lid));
    return createHash('sha256').update(value, 'utf8').digest('hex');
}

function selectedVendor(vendor, slot, fingerprint) {
    assert.match(slot || '', slotPattern);
    assert.match(fingerprint || '', fingerprintPattern);
    const providerPath = '/api/sessions/' + slot;
    const json = (path, signal) => vendor(path, 'GET', undefined, signal).then(r => r.json());
    async function readSelected(signal) {
        const session = await json(providerPath, signal);
        assert.equal(session.name, slot);
        assert.ok(states.includes(session.status));
        assert.equal(session.config?.noweb?.store?.enabled, false);
        assert.ok(session.config.webhooks == null || Array.isArray(session.config.webhooks) && session.config.webhooks.length === 0);
        if (session.status === 'WORKING') {
            assert.equal(normalizeIdentity(await json(providerPath + '/me', signal)), fingerprint);
        }
        return session;
    }
    return async (path, method = 'GET', body, signal) => {
        // No creation, QR, logout, arbitrary reads, or calls to another slot.
        if (method === 'GET' && path === '/api/server/version') return vendor(path, method, body, signal);
        if (method === 'GET' && path === '/api/sessions?all=true') {
            const list = await json(path, signal);
            assert.ok(Array.isArray(list) && list.length > 0);
            assert.equal(new Set(list.map(row => row.name)).size, list.length);
            assert.ok(list.every(row => row.status === 'STOPPED' && slotPattern.test(row.name)));
            const selected = list.filter(row => row.name === slot);
            assert.equal(selected.length, 1);
            const session = await readSelected(signal);
            assert.equal(session.status, 'STOPPED');
            return Response.json([{...session, name: 'default'}]);
        }
        if (method === 'GET' && path === statusPath) {
            const session = await readSelected(signal);
            return Response.json({...session, name: 'default'});
        }
        if (method === 'POST' && path === statusPath + '/start' && body === undefined) {
            assert.equal((await readSelected(signal)).status, 'STOPPED');
            return vendor(providerPath + '/start', method, undefined, signal);
        }
        if (method === 'POST' && ['/api/sendText', '/api/sendImage'].includes(path)) {
            assert.equal(body?.session, 'default');
            assert.equal((await readSelected(signal)).status, 'WORKING');
            return vendor(path, method, {...body, session: slot}, signal);
        }
        throw Error('Operation not supported by the selected catalog sender.');
    };
}
// Named worker only. The underlying guard has already verified ownership,
// allowed path and provider result before emitting owned-v1; selectedVendor
// checks the actual linked identity on Working status and immediately
// before a send. The private response binds the server's configuration to
// precisely the supervisor's selected account rather than to an alias alone.
function withCatalogProof(handle, fingerprint) {
    assert.match(fingerprint || '', fingerprintPattern);
    return async function (req, res) {
        const writeHead = res.writeHead;
        res.writeHead = function (code, headers) {
            if (code === 200 && headers?.['X-Intelliman-Guard'] === 'owned-v1')
                headers = {...headers, 'X-Intelliman-Catalog-Account': fingerprint};
            return writeHead.call(this, code, headers);
        };
        try {
            await handle(req, res);
        } finally {
            res.writeHead = writeHead;
        }
    };
}
module.exports = {selectedVendor, normalizeIdentity, slotPattern, fingerprintPattern, withCatalogProof};
