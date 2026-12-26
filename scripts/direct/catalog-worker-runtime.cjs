// Private named-slot sender: reuse the checked Direct guard HTTP handler and policy.
'use strict';
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const {randomBytes} = require('node:crypto');
const {once} = require('node:events');
const fs = require('node:fs/promises');
const {createServer} = require('node:http');
const {setTimeout: sleep} = require('node:timers/promises');
const {configure, handler} = require('./guard.cjs');
const {catalogClaim} = require('./catalog-claim.cjs');
const {selectedVendor, withCatalogProof} = require('./catalog-worker.cjs');
const {catalogTargetHistory} = require('./catalog-target-history.cjs');
const {createGroupAdminCatalog, administrationHandler} = require('./group-admin-catalog.cjs');
const {catalogInvitation,checkedBindings} = require('./catalog-invitation.cjs');
const senderWebVersion = require('../poc/sender-version.cjs');

// Never include provider responses, filesystem names, identifiers, or exception text.
function faultReceipt(stage, error) {
    const stages = ['claim-acquire','web-version','private-root','claim-verify','vendor-spawn','vendor-configure',
        'vendor-version','vendor-list','vendor-selected','vendor-identity','vendor-start','claim-monitor','vendor-exit','claim-request'];
    const codes = ['EEXIST','ENOENT','ENOTDIR','EACCES','EPERM','ENOSPC','EIO','ECONNREFUSED','ECONNRESET','ETIMEDOUT','ERR_ASSERTION','ABORT_ERR'];
    const code = codes.includes(error?.code) ? error.code : codes.includes(error?.cause?.code) ? error.cause.code : 'other';
    return 'IM-CATALOG-FAULT stage=' + (stages.includes(stage) ? stage : 'other') + ' code=' + code;
}

// Invitation enablement comes only from explicit role configuration. The
// scope is durable deployment identity, not a different runtime capability.
// The same protected projection supplies both the worker and supervisor's
// owner name; require actual native Container Apps metadata in this process.
function invitationStartupBindings(env) {
    const name=env.INTELLIMAN_INVITATION_OWNING_APP;
    if(env.INTELLIMAN_INVITATION_ENABLED!=='true'
        ||!['TEST','PROD'].includes(env.INTELLIMAN_INVITATION_SCOPE)
        ||typeof name!=='string'||name!==name.trim()||!(/^[a-z][a-z0-9-]{0,30}[a-z0-9]$/).test(name)
        ||name.includes('--')||env.CONTAINER_APP_NAME!==name)throw Error('Invitation startup refused.');
    try {
        const raw=env.INTELLIMAN_INVITATION_BINDINGS;
        assert.ok(typeof raw==='string'&&Buffer.byteLength(raw,'utf8')<=32*1024);
        const bindings=JSON.parse(raw);
        checkedBindings(bindings);
        // Allowed projection keys/values are ASCII and contain no JSON
        // whitespace or escapes. Compare its original lexical content
        // after JSON whitespace only, before claim/provider startup, so
        // JSON.parse silently collapsing duplicate properties cannot qualify.
        assert.equal(raw.replace(/[ \t\r\n]/g,''),JSON.stringify(bindings));
        return bindings;
    } catch {throw Error('Invitation startup refused.');}
}

function main() {
    const mode = process.env.INTELLIMAN_SENDER_MODE;
    if (mode === 'standby') {
        // An inert revision never opens an auth mount, even if Azure starts it briefly.
        createServer((req, res) => res.writeHead(403, {'Cache-Control': 'no-store'}).end()).listen(3000, '127.0.0.1');
        return;
    }
    const secret = process.env.WHATSAPP_SENDER_GUARD_KEY;
    if (!['worker', 'operator', 'administration', 'invitation'].includes(mode) || !/^[0-9a-f]{64}$/.test(secret || '')) process.exit(1);
    const slot = process.env.INTELLIMAN_CATALOG_SLOT;
    const fingerprint = process.env.INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT;
    let invitationBindings;
    if(mode==='invitation'){
        try {invitationBindings=invitationStartupBindings(process.env);}
        catch {process.exit(1);}
    }
    const claim = catalogClaim('/mnt/sender', () => fs.readFile('/proc/self/mountinfo', 'utf8'), slot);
    const key = randomBytes(32).toString('hex');
    let phase = 'idle', stage = 'claim-acquire', child, exited, startup, monitor, shutdown;
    const active = () => ['starting', 'ready'].includes(phase);
    const ready = () => phase === 'ready';
    async function rawVendor(path, method = 'GET', data, signal = AbortSignal.timeout(3500), administration = false) {
        if (phase === 'starting') {
            stage = path === '/api/server/version' ? 'vendor-version' : path === '/api/sessions?all=true' ? 'vendor-list'
                : path.endsWith('/start') ? 'vendor-start' : path.endsWith('/me') ? 'vendor-identity' : 'vendor-selected';
        }
        const response = await fetch('http://127.0.0.1:3001' + path, {method, signal, redirect: 'error',
            headers: {'X-Api-Key': key, 'Content-Type': 'application/json', Accept: mode==='invitation'?'application/json, text/plain, text/html':'application/json'},
            body: data ? JSON.stringify(data) : undefined});
        if (!administration) assert.ok(response.status === 200 || (method === 'POST' && response.status === 201));
        return response;
    }
    const vendor = selectedVendor(rawVendor, slot, fingerprint);
    function stop(fault) {
        if (shutdown) return shutdown;
        phase = 'stopping';
        shutdown = (async () => {
            if (child && child.exitCode === null && !child.signalCode) {
                child.kill(fault ? 'SIGKILL' : 'SIGTERM');
                await Promise.race([exited, sleep(45000, null, {ref: false})]);
                if (child.exitCode === null && !child.signalCode) { fault = true; child.kill('SIGKILL'); }
            }
            if (exited) await exited;
            if (!fault) {
                await startup?.catch(() => {});
                await monitor;
                await claim.release();
            }
            process.exit(fault ? 1 : 0);
        })().catch(() => process.exit(1));
        return shutdown;
    }
    function fault(where, error) {
        if (active()) console.error(faultReceipt(where, error));
        stop(true);
    }
    async function run() {
        stage = 'claim-acquire';
        await claim.acquire(false, active);
        stage = 'web-version';
        const version = await senderWebVersion();
        stage = 'private-root';
        const root = await fs.mkdtemp('/tmp/catalog-dispatch-');
        await fs.symlink(claim.directory, root + '/noweb');
        stage = 'claim-verify';
        await claim.verify();
        assert.ok(active());
        stage = 'vendor-spawn';
        child = spawn(process.execPath, ['dist/main'], {cwd: '/app', stdio: 'ignore', env: {
            PATH: process.env.PATH, HOME: '/tmp', PORT: '3001', WAHA_API_KEY: key,
            WHATSAPP_DEFAULT_ENGINE: 'NOWEB', WAHA_LOCAL_STORE_BASE_DIR: root, WAHA_NAMESPACE: 'metadata',
            WAHA_SESSION_NAMESPACE: 'noweb', WAHA_NOWEB_WA_VERSION: version,
            NODE_OPTIONS: '--network-family-autoselection-attempt-timeout=2000',
            WAHA_WORKER_RESTART_SESSIONS: 'False', WHATSAPP_RESTART_ALL_SESSIONS: 'False',
            WAHA_PRINT_QR: 'False', WAHA_DASHBOARD_ENABLED: 'False', WHATSAPP_SWAGGER_ENABLED: 'False'
        }});
        exited = once(child, 'exit');
        exited.then(() => fault('vendor-exit'), error => fault('vendor-exit', error));
        monitor = (async () => { while (active()) { await claim.verify(); await sleep(2000); } })();
        monitor.catch(error => fault('claim-monitor', error));
        stage = 'vendor-configure';
        await configure(claim, vendor, active);
        assert.ok(active());
        phase = 'ready';
    }
    function start() {
        if (phase !== 'idle') return;
        phase = 'starting';
        startup = run();
        startup.catch(error => fault(stage, error));
    }
    async function verify() {
        try { await claim.verify(); }
        catch (error) { fault('claim-request', error); throw Error(); }
    }
    process.on('SIGTERM', () => stop(false));
    process.on('SIGINT', () => stop(false));
    const guard = handler({secret, worker: mode === 'worker', start, ready, verify, vendor});
    const handle = mode === 'invitation' ? catalogInvitation({secret,slot,fingerprint,bindings:invitationBindings,
        start,ready,verify,vendor:(path,method,body,signal)=>rawVendor(path,method,body,signal,true)})
        : mode === 'administration' ? administrationHandler({secret,start,ready,
        adapter:createGroupAdminCatalog({vendor:(path,method,body,signal)=>rawVendor(path,method,body,signal,true),
            verifyOwned:async()=>{await verify();return ready();},slot,fingerprint,groups:JSON.parse(process.env.INTELLIMAN_ADMIN_GROUPS||'[]'),key:secret})})
        : mode === 'worker' ? withCatalogProof(guard, fingerprint) : guard;
    const historyEnabled=mode==='worker' && process.env.INTELLIMAN_TARGET_HISTORY_ENABLED==='true';
    const history=mode==='worker' ? catalogTargetHistory({enabled:historyEnabled,secret,ready,verify,vendor:rawVendor,slot,fingerprint}) : null;
    createServer((req, res) => (history ? history(req,res,handle) : handle(req,res)).catch(() => {
        if (!res.headersSent) res.writeHead(503, {'Cache-Control': 'no-store'});
        res.end();
    })).listen(3000, '127.0.0.1');
}
module.exports = {main, faultReceipt, invitationStartupBindings};
if (require.main === module) main();
