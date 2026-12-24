// One incident-specific TEST control-metadata repair. Never start WAHA or open a session file.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {createHash} = require('node:crypto');
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const digest = /^[0-9a-f]{64}$/;
async function inspect(root) {
    const owner = root + '/owner';
    assert.ok((await fs.lstat(owner)).isDirectory());
    const entries = await fs.readdir(owner);
    assert.ok(entries.length === 1 && uuid.test(entries[0]));
    const witness = owner + '/' + entries[0];
    const stat = await fs.lstat(witness);
    assert.ok(stat.isFile() && stat.size === 36);
    const token = await fs.readFile(witness, 'utf8');
    assert.match(token, uuid);
    return {witness, owner, proof:createHash('sha256').update(entries[0] + ':' + token).digest('hex')};
}
async function release(root, proof) {
    assert.match(proof, digest);
    const before = await inspect(root);
    assert.equal(before.proof, proof);
    await fs.unlink(before.witness);
    await fs.rmdir(before.owner);
    try { await fs.lstat(before.owner); throw Error(); }
    catch (error) { assert.equal(error.code, 'ENOENT'); }
}
async function inertMount() {
    const root = '/mnt/sender';
    assert.equal(process.env.INTELLIMAN_SENDER_MODE,'operator');
    assert.match(process.env.INTELLIMAN_CATALOG_SLOT || '',/^im-[a-f0-9]{32}$/);
    assert.match(process.env.INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT || '',digest);
    const mounts = await fs.readFile('/proc/self/mountinfo','utf8');
    assert.ok(mounts.split('\n').some(line => line.split(' ')[4] === root && line.includes(' - cifs ')));
    const cmd = await fs.readFile('/proc/1/cmdline','utf8');
    assert.ok(cmd.split('\0').includes('setInterval(()=>{},1000);'));
    for (const pid of (await fs.readdir('/proc')).filter(x => /^\d+$/.test(x))) {
        let args;
        try { args=(await fs.readFile('/proc/'+pid+'/cmdline','utf8')).split('\0'); }
        catch (error) { if (error.code==='ENOENT'||error.code==='ESRCH') continue; throw error; }
        assert.ok(!args.some(a=>a==='dist/main'||a==='/app/dist/main'));
    }
    return root;
}
async function cli(mode, proof) {
    try {
        const root=await inertMount();
        if (mode==='inspect') {
            const checked=await inspect(root);
            console.log('IM-CATALOG-CLAIM inspected '+checked.proof);
        } else if (mode==='release') {
            await release(root,proof);
            console.log('IM-CATALOG-CLAIM removed');
        } else throw Error();
    } catch { console.log('IM-CATALOG-CLAIM refused'); process.exitCode=2; }
}
// The independent live readback established the marker existed by this UTC
// cutoff, while the other mount users were stopped. Reject any newer marker.
const incidentCutoff=Date.parse('2026-12-24T01:27:00Z');
async function oldClaim(root, cutoff) {
    const checked=await inspect(root);
    const owner=await fs.lstat(checked.owner), witness=await fs.lstat(checked.witness);
    assert.ok(owner.mtimeMs<=cutoff && witness.mtimeMs<=cutoff);
    return checked;
}
async function repairPid1() {
    let phase='process';
    try {
        // This profile never spawns WAHA. The checked ARM workflow alone installs
        // the repair as the PID1 command after all other mount users stop.
        assert.equal(process.pid,1);
        assert.equal(process.env.INTELLIMAN_SENDER_MODE,'operator');
        const slot=process.env.INTELLIMAN_CATALOG_SLOT || '';
        assert.match(slot,/^im-[a-f0-9]{32}$/);
        assert.match(process.env.INTELLIMAN_CATALOG_ACCOUNT_FINGERPRINT || '',digest);
        const root='/mnt/sender';
        phase='mount';
        assert.ok((await fs.readFile('/proc/self/mountinfo','utf8')).split('\n').some(line=>line.split(' ')[4]===root&&line.includes(' - cifs ')));
        async function savedFiles() {
            for (const name of ['.waha.session.config.json','creds.json']) {
                const stat=await fs.lstat(root+'/noweb/'+slot+'/'+name);
                assert.ok(stat.isFile()&&stat.size>0);
            }
        }
        phase='saved-files';await savedFiles();
        phase='marker';
        const first=await oldClaim(root,incidentCutoff);
        await new Promise(resolve=>setTimeout(resolve,500));
        const second=await oldClaim(root,incidentCutoff);
        assert.equal(first.proof,second.proof);
        phase='release';await release(root,first.proof);
        phase='saved-files-after';await savedFiles();
        console.log('IM-CATALOG-REPAIR removed-and-saved-files-present');
    } catch {
        console.log('IM-CATALOG-REPAIR refused phase='+phase);
    }
    // Stay inert for the bounded cloud readback; no restart, provider or network.
    setInterval(()=>{},1000);
}
module.exports={inspect,release,cli,oldClaim,repairPid1};
