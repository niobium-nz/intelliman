// Private PROD catalog WAHA sidecar. A selected Dispatcher must never share the volume concurrently.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {spawn} = require('node:child_process');
const {once} = require('node:events');
const {setTimeout: sleep} = require('node:timers/promises');
const {catalogClaim} = require('./catalog-claim.cjs');
const {observe}=require('./catalog-pause-observer.cjs');
const {performance}=require('node:perf_hooks');

async function main(filesystem = 'cifs') {
    assert.ok(process.env.WAHA_API_KEY && process.env.WAHA_API_KEY.length >= 32);
    const claim = catalogClaim('/mnt/onboarding', () => fs.readFile('/proc/self/mountinfo', 'utf8'), null, filesystem);
    let stopping = false, child, exited, monitor, shutdown;
    // Only the private TEST projection sets this internal diagnostic flag.
    const trace=process.env.INTELLIMAN_CATALOG_PAUSE_TRACE==='TEST-PAUSE';
    const setup = (async () => {
        await claim.acquire(false, () => !stopping);
        const root = await fs.mkdtemp('/tmp/intelliman-onboarding-waha.');
        await fs.mkdir(root + '/metadata');
        await fs.symlink(claim.directory, root + '/noweb');
        await claim.verify();
        assert.ok(!stopping);
        child = spawn(process.execPath, ['dist/main'], {cwd: '/app', stdio: trace ? ['ignore','pipe','pipe'] : 'ignore', env: {
            ...process.env, ...(trace ? {WAHA_LOG_FORMAT: 'JSON', WAHA_LOG_LEVEL: 'info'} : {}),
            WAHA_LOCAL_STORE_BASE_DIR: root, WAHA_NAMESPACE: 'metadata', WAHA_SESSION_NAMESPACE: 'noweb',
            WAHA_WORKER_RESTART_SESSIONS: 'False', WHATSAPP_RESTART_ALL_SESSIONS: 'False', WAHA_PRINT_QR: 'False',
            WHATSAPP_START_SESSION: '', WAHA_DASHBOARD_ENABLED: 'False', WHATSAPP_SWAGGER_ENABLED: 'False'
        }});
        if (trace) {
            const start=performance.now();
            observe(child.stdout, line=>console.log(line), start);
            observe(child.stderr, line=>console.log(line), start);
        }
        exited = once(child, 'exit');
        exited.then(() => stop(!stopping), () => stop(true));
        monitor = (async () => { while (!stopping) { await claim.verify(); await sleep(2000); } })();
        monitor.catch(() => stop(true));
    })();
    function stop(fault) {
        if (shutdown) return shutdown;
        stopping = true;
        shutdown = (async () => {
            await setup.catch(() => {});
            if (child && child.exitCode === null && !child.signalCode) {
                child.kill(fault ? 'SIGKILL' : 'SIGTERM');
                await Promise.race([exited, sleep(45000, null, {ref: false})]);
                if (child.exitCode === null && !child.signalCode) { fault = true; child.kill('SIGKILL'); }
            }
            if (exited) await exited;
            if (!fault) { await monitor; await claim.release(); }
            process.exit(fault ? 1 : 0);
        })().catch(() => process.exit(1));
        return shutdown;
    }
    process.on('SIGTERM', () => stop(false));
    process.on('SIGINT', () => stop(false));
    setup.catch(() => stop(true));
}
module.exports = {main};
if (require.main === module) main().catch(() => process.exit(1));
