// Whole-share exclusive ownership shared by the private catalog operator and its selected worker.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {randomUUID} = require('node:crypto');
const {setTimeout: sleep} = require('node:timers/promises');
const SLOT = /^im-[a-f0-9]{32}$/;

function catalogClaim(root, mounts, slot = null, filesystem = 'cifs') {
    assert.ok(slot === null || SLOT.test(slot));
    assert.ok(['cifs', 'ext4', 'xfs', 'btrfs', 'overlay', 'tmpfs'].includes(filesystem));
    const directory = root + '/noweb';
    const owner = root + '/owner';
    const name = randomUUID();
    const witness = owner + '/' + name;
    const token = randomUUID();
    let held = false, checking = Promise.resolve();
    async function file(path) {
        const stat = await fs.lstat(path);
        assert.ok(stat.isFile() && stat.size > 0);
    }
    async function check() {
        assert.ok(held);
        assert.deepEqual(await fs.readdir(owner), [name]);
        assert.equal(await fs.readFile(witness, 'utf8'), token);
        assert.ok((await fs.lstat(directory)).isDirectory());
        if (slot !== null) {
            assert.ok((await fs.lstat(directory + '/' + slot)).isDirectory());
            await file(directory + '/' + slot + '/.waha.session.config.json');
            await file(directory + '/' + slot + '/creds.json');
        }
        // Like the legacy sender, verify that the owned mount remains writable.
        const probe = owner + '/.check-' + randomUUID();
        const handle = await fs.open(probe, 'wx', 0o600);
        try { await handle.writeFile(token); await handle.sync(); }
        finally { await handle.close(); }
        await fs.unlink(probe);
        assert.equal(await fs.readFile(witness, 'utf8'), token);
    }
    function verify() {
        // Monitor and request checks must not race each other's write probes.
        const next = checking.then(async () =>
            assert.equal(await Promise.race([check(), sleep(4000, 'timeout', {ref: false})]), undefined));
        checking = next.catch(() => {});
        return next;
    }
    return {directory, configured: slot !== null, verify,
        async acquire(bootstrap = false, active = () => true) {
            assert.equal(bootstrap, false);
            assert.ok((await mounts()).split('\n').some(line => line.split(' ')[4] === root && line.includes(' - ' + filesystem + ' ')));
            assert.ok(active() && !held);
            // Fail immediately if the other process still owns this share. It must be stopped, not overridden.
            await fs.mkdir(owner);
            await fs.writeFile(witness, token, {flag: 'wx', mode: 0o600});
            held = true;
            if (slot === null) await fs.mkdir(directory, {recursive: true});
            await verify();
        },
        async release() {
            if (!held) return;
            await verify();
            await fs.unlink(witness);
            await fs.rmdir(owner);
            held = false;
        }};
}
module.exports = {catalogClaim};
