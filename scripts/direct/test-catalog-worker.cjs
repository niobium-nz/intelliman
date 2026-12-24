'use strict';
const assert = require('node:assert/strict');
const {test} = require('node:test');
const {createHash} = require('node:crypto');
const {configure, validate} = require('./guard.cjs');
const {selectedVendor, normalizeIdentity} = require('./catalog-worker.cjs');
const first = 'im-' + '1'.repeat(32);
const other = 'im-' + '2'.repeat(32);
const fingerprint = createHash('sha256').update('123@c.us').digest('hex');
const config = {noweb: {store: {enabled: false}}, webhooks: []};
function fixture() {
    const calls = [], sessions = [{name: first, status: 'STOPPED', config}, {name: other, status: 'STOPPED', config}];
    let identity = {id: '123@s.whatsapp.net'};
    const vendor = async (path, method, body) => {
        calls.push({path, method, body});
        if (path === '/api/server/version') return Response.json({version: '2026.11.1', engine: 'NOWEB'});
        if (path === '/api/sessions?all=true') return Response.json(sessions);
        if (path === '/api/sessions/' + first) return Response.json(sessions[0]);
        if (path === '/api/sessions/' + first + '/me') return Response.json(identity);
        if (path === '/api/sessions/' + first + '/start') { sessions[0].status = 'WORKING'; return Response.json({name: first}); }
        if (['/api/sendText', '/api/sendImage'].includes(path)) return Response.json({key: {remoteJid: body.chatId, fromMe: true, id: 'fictional'}});
        throw Error('Unexpected fixture path');
    };
    return {calls, sessions, setIdentity: value => {identity = value;}, selected: selectedVendor(vendor, first, fingerprint)};
}
const text = {session: 'default', chatId: '123@g.us', text: 'fictional', linkPreview: false};
test('one chosen saved slot is resumed; explicit default facade maps sends without touching another account', async () => {
    const f = fixture();
    await configure({configured: true, verify: async () => {}}, f.selected, () => true);
    assert.equal(f.sessions[0].status, 'WORKING');
    assert.equal(f.sessions[1].status, 'STOPPED');
    assert.equal((await (await f.selected('/api/sessions/default')).json()).name, 'default');
    validate('/api/sendText', text);
    await f.selected('/api/sendText', 'POST', text);
    const sent = f.calls.filter(x => x.path === '/api/sendText');
    assert.deepEqual(sent, [{path: '/api/sendText', method: 'POST', body: {...text, session: first}}]);
    assert.equal(text.session, 'default');
    assert.ok(f.calls.every(x => !x.path.includes(other)));
});
test('changed account or another running slot prevents activation/send; no pairing or arbitrary endpoints', async () => {
    const f = fixture();
    f.sessions[1].status = 'WORKING';
    await assert.rejects(configure({configured: true, verify: async () => {}}, f.selected, () => true));
    assert.equal(f.sessions[0].status, 'STOPPED');
    f.sessions[1].status = 'STOPPED';
    await configure({configured: true, verify: async () => {}}, f.selected, () => true);
    f.setIdentity({id: '124@c.us'});
    await assert.rejects(f.selected('/api/sendText', 'POST', text));
    assert.equal(f.calls.filter(x => x.path === '/api/sendText').length, 0);
    const count = f.calls.length;
    for (const [path, method] of [['/api/default/auth/qr', 'GET'], ['/api/sessions', 'POST'], ['/api/sessions/' + other + '/start', 'POST'], ['/api/sessions/default/logout', 'POST']]) await assert.rejects(f.selected(path, method));
    assert.equal(f.calls.length, count);
    assert.equal(normalizeIdentity({id: '123@s.whatsapp.net'}), fingerprint);
    assert.throws(() => selectedVendor(() => {}, '../default', fingerprint));
    assert.throws(() => normalizeIdentity({id: '123@g.us'}));
});

test('named worker proof accompanies only verified successful guard replies', async () => {
    const {Readable} = require('node:stream');
    const {EventEmitter} = require('node:events');
    const {handler} = require('./guard.cjs');
    const {withCatalogProof} = require('./catalog-worker.cjs');
    const f = fixture();
    const secret = 'a'.repeat(64);
    await configure({configured: true, verify: async () => {}}, f.selected, () => true);
    const ordinary = handler({secret, worker: true, start: () => {}, ready: () => true, verify: async () => {}, vendor: f.selected});
    const named = withCatalogProof(ordinary, fingerprint);
    async function call(handle, data, key = secret) {
        const req = Readable.from(data ? [JSON.stringify(data)] : []);
        Object.assign(req, {url: data ? '/api/sendText' : '/api/sessions/default',
            method: data ? 'POST' : 'GET', headers: {'x-api-key': key, 'content-type': 'application/json'}});
        const res = new EventEmitter();
        res.writeHead = (code, headers) => Object.assign(res, {code, headers});
        res.end = body => {res.body = body;};
        await handle(req, res);
        return res;
    }
    assert.equal((await call(ordinary)).headers['X-Intelliman-Catalog-Account'], undefined);
    assert.equal((await call(named)).headers['X-Intelliman-Catalog-Account'], fingerprint);
    const receipt = await call(named, text);
    assert.equal(receipt.headers['X-Intelliman-Catalog-Account'], fingerprint);
    assert.ok(!String(receipt.body).includes(fingerprint));
    const refused = await call(named, null, 'b'.repeat(64));
    assert.equal(refused.code, 403);
    assert.equal(refused.headers['X-Intelliman-Catalog-Account'], undefined);
    f.setIdentity({id: '999@c.us'});
    await assert.rejects(call(named, text));
    assert.equal(f.calls.filter(c => c.path === '/api/sendText').length, 1);
});

test('operator and named worker share a whole-volume exclusive claim; only selected slot needs credentials', async t => {
    const fs = require('node:fs/promises');
    const {tmpdir} = require('node:os');
    const {join} = require('node:path');
    const {catalogClaim} = require('./catalog-claim.cjs');
    const root = await fs.mkdtemp(join(tmpdir(), 'catalog-claim-'));
    t.after(() => fs.rm(root, {recursive: true, force: true}));
    const mounts = async () => '1 2 3 / ' + root + ' rw - cifs fictional rw\n';
    const operator = catalogClaim(root, mounts);
    const worker = catalogClaim(root, mounts, first);
    await operator.acquire();
    await assert.rejects(worker.acquire());
    await fs.mkdir(join(root, 'noweb', first));
    await fs.mkdir(join(root, 'noweb', other));
    await fs.writeFile(join(root, 'noweb', first, '.waha.session.config.json'), '{}');
    await fs.writeFile(join(root, 'noweb', first, 'creds.json'), 'fictional');
    await operator.release();
    await worker.acquire();
    await assert.rejects(operator.acquire());
    await worker.verify();
    await worker.release();
    assert.deepEqual((await fs.readdir(join(root, 'noweb'))).sort(), [first, other]);
    assert.equal(await fs.readFile(join(root, 'noweb', first, 'creds.json'), 'utf8'), 'fictional');
    assert.deepEqual(await fs.readdir(join(root, 'noweb', other)), []);
});

// Startup receipts preserve useful failure classification without copying raw errors.
{
    const {faultReceipt} = require('./catalog-worker-runtime.cjs');
    const assert = require('node:assert/strict');
    assert.equal(faultReceipt('claim-acquire', {code:'EEXIST',message:'fictional private detail'}), 'IM-CATALOG-FAULT stage=claim-acquire code=EEXIST');
    assert.equal(faultReceipt('vendor-list', {code:'ERR_ASSERTION',actual:'fictional data'}), 'IM-CATALOG-FAULT stage=vendor-list code=ERR_ASSERTION');
    assert.equal(faultReceipt('fictional private stage', {code:'fictional private code'}), 'IM-CATALOG-FAULT stage=other code=other');
}
