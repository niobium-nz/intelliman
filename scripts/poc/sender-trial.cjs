// IM-102 #8. Attached only to the protected TEST trial. No queue access or automatic delivery.
'use strict';

const senderTrial = (() => {
    const {createHash, randomBytes} = require('node:crypto');
    const files = require('node:fs/promises');
    const {join} = require('node:path');
    const digest = '7f9b4696305c317e8ee9e647bf8e8c92a0f80794107814574b7d4a58b1566829';
    const hex = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
    const exact = (object, keys) => object && Object.keys(object).sort().join(',') === keys;
    const confirmed = (result, id) => result?.key?.remoteJid === id && result.key.fromMe === true &&
        typeof result.key.id === 'string' && result.key.id.trim().length > 0;
    function fixture(body) {
        if (!exact(body, 'caption,grant,png,text,ticket') || !hex(body.ticket)) return false;
        const values = [body.text, body.caption, body.png];
        return values.every(item => typeof item === 'string' && !item.includes('\0')) &&
            createHash('sha256').update(values.join('\0')).digest('hex') === digest;
    }

    // Compare only file metadata across startup. Never read or log credential bytes or session identifiers.
    async function credential(root) {
        const stat = await files.lstat(join(root, 'noweb/default/creds.json'), {bigint:true});
        if (!stat.isFile() || stat.size === 0n) throw Error();
        return [stat.mtimeNs, stat.size].join('/');
    }

    async function create({root, key, inventory, read, owned, submit, now = () => performance.now()}) {
        const initial = await credential(root);
        const reservation = join(root, 'f02-v1');
        let preview;
        let busy = false;
        async function storage() {
            return initial === await credential(root) ? 'present' : 'updated';
        }
        async function outcome(stage, more) {
            return {stage, storage:await storage().catch(() => 'unknown'), ...more};
        }
        async function reserved() {
            try {
                await files.lstat(reservation);
                return true;
            } catch (error) {
                if (error.code !== 'ENOENT') throw error;
                return false;
            }
        }
        return async function perform(op, body, signal) {
            if (busy || !hex(body?.grant)) return outcome('changed');
            busy = true;
            let stage = 'changed';
            try {
                const previous = preview;
                preview = undefined;
                async function check() {
                    signal.throwIfAborted();
                    if (await owned() !== true) throw Error();
                    await credential(root);
                    signal.throwIfAborted();
                }
                await check();
                if (await reserved()) return await outcome('reserved');
                const observe = reference => inventory.snapshot(path => read(path, signal), key, reference);
                if (op === 'preview' && exact(body, 'grant,reference')) {
                    const row = await observe(body.reference);
                    await check();
                    const ticket = randomBytes(32).toString('hex');
                    preview = {ticket, grant:body.grant, reference:body.reference, stamp:row.stamp, until:now() + 120000};
                    return await outcome('preview', {ticket, name:row.name, size:row.size, created:row.created});
                }
                if (op !== 'deliver' || !fixture(body) || !previous || previous.ticket !== body.ticket ||
                    previous.grant !== body.grant || now() >= previous.until) throw Error();
                const validate = async () => {
                    const row = await observe(previous.reference);
                    if (row.stamp !== previous.stamp) throw Error();
                    await check();
                    if (now() >= previous.until) throw Error();
                    return row.id;
                };
                const chatId = await validate();
                // Single reservation for both submissions across restarts. Never remove or steal it.
                await files.mkdir(reservation, {mode:0o700});
                await check();
                if (now() >= previous.until) throw Error();
                stage = 'text-uncertain';
                const text = await submit('/api/sendText', {session:'default', chatId, text:body.text, linkPreview:false}, signal);
                if (!confirmed(text, chatId)) throw Error();
                stage = 'text-only';
                if (await validate() !== chatId) throw Error();
                stage = 'image-uncertain';
                const photo = await submit('/api/sendImage', {session:'default', chatId, caption:body.caption,
                    file:{mimetype:'image/png', filename:'intelliman-test.png', data:body.png}}, signal);
                if (!confirmed(photo, chatId) || text.key.id === photo.key.id) throw Error();
                await check();
                return await outcome('accepted');
            } catch {
                return await outcome(stage);
            } finally {
                busy = false;
            }
        };
    }

    return {create};
})();

module.exports = senderTrial;
