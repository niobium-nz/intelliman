// IM-102 #8 / IM-103 #9. Private issuer and reader for one authorized queue experiment.
// Neither operation can publish a command, call the vendor's send API or renew a grant.
'use strict';

const {randomBytes} = require('node:crypto');
const fs = require('node:fs/promises');
const {join} = require('node:path');
const {snapshot} = require('./sender-destinations.cjs');
const {seal, guid, content, validAt} = require('./direct-approval.cjs');

const hex = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
function folder(root, run) {
    if (!guid(run)) throw Error();
    return join(root, 'f05-permit-' + run);
}

// The marker is written last. An incomplete or abandoned record cannot be overwritten.
async function readConsent(root, run, now = Date.now) {
    const path = folder(root, run);
    if (!(await fs.lstat(path)).isDirectory() || !(await fs.lstat(join(path, 'ready'))).isDirectory()) throw Error();
    const file = join(path, 'permit.json');
    const stat = await fs.lstat(file);
    if (!stat.isFile() || stat.size === 0 || stat.size > 256) throw Error();
    const permit = JSON.parse(await fs.readFile(file, 'utf8'));
    if (Object.keys(permit).sort().join(',') !== 'at,audience,target' ||
        !hex(permit.target) || !hex(permit.audience) || !validAt(now(), permit.at)) throw Error();
    // The sender independently checks both HMACs against a fresh eligible group snapshot.
    return permit;
}

function createConsent({root, run, key, owned, read, elapsed = () => performance.now(), now = Date.now}) {
    const path = folder(root, run);
    let preview;
    let busy = false;
    return async function perform(operation, body, signal) {
        const changed = {stage:'changed', storage:'unknown'};
        const reserved = {stage:'reserved', storage:'unknown'};
        if (busy || !hex(body?.grant) || body.run !== run) return changed;
        busy = true;
        const previous = preview;
        preview = undefined;
        let claimed = false;
        try {
            const grant = body.grant;
            const keys = Object.keys(body).sort().join(',');
            async function check() {
                signal.throwIfAborted();
                if (await owned() !== true) throw Error();
                signal.throwIfAborted();
                if (operation === 'authorize' && (!previous || elapsed() >= previous.until)) throw Error();
            }
            const observe = reference => snapshot(endpoint => read(endpoint, signal), key, reference);
            await check();
            try {
                await fs.lstat(path);
                return reserved;
            } catch (error) {
                if (error.code !== 'ENOENT') throw error;
            }
            if (operation === 'preview' && keys === 'grant,reference,run') {
                const reference = body.reference;
                const row = await observe(reference);
                await check();
                const ticket = randomBytes(32).toString('hex');
                preview = {ticket, grant, reference, stamp:row.stamp, until:elapsed()+120000};
                return {stage:'preview', storage:'unknown', ticket, name:row.name, size:row.size, created:row.created};
            }
            if (operation !== 'authorize' || keys !== 'grant,run,text,ticket' ||
                body.ticket !== previous.ticket || grant !== previous.grant || body.text !== content(run)) return changed;
            const row = await observe(previous.reference);
            if (row.stamp !== previous.stamp) return changed;
            await check();
            const data = JSON.stringify(seal(key,run,previous.reference,row.stamp,now()));
            await fs.mkdir(path,{mode:0o700});
            claimed = true;
            const file = join(path,'permit.json');
            const record = await fs.open(file,'wx',0o600);
            try {
                await record.writeFile(data);
                await record.sync();
            } finally {
                await record.close();
            }
            if (await fs.readFile(file,'utf8') !== data) throw Error();
            await check();
            await fs.mkdir(join(path,'ready'),{mode:0o700});
            if (JSON.stringify(await readConsent(root,run,now)) !== data) throw Error();
            return {stage:'authorized',storage:'unknown'};
        } catch (error) {
            return claimed || error?.code === 'EEXIST' ? reserved : changed;
        } finally {
            busy = false;
        }
    };
}

module.exports = {createConsent, readConsent};
