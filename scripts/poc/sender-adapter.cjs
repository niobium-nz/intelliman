// IM-106 #12. One TEST reservation for both calls from the typed sender.
// The supervisor holds the real WAHA key. No session files or receipts leave it.
'use strict';
const adapterTrial = (() => {
    const fs = require('node:fs/promises');
    const {createHash, randomBytes} = require('node:crypto');
    const {join} = require('node:path');
    const previewMs = 10 * 60 * 1000;
    const fixture = '621cd2ed538a3166dc017c463c98c9cacccb8dbc1471e151b514ca47a4f89f1a';
    const exact = (body, fields) => body && Object.keys(body).sort().join(',') === fields;
    const hex = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);

    async function linked(root) {
        try {
            const file = await fs.lstat(join(root, 'noweb/default/creds.json'));
            return file.isFile() && file.size > 0;
        } catch {
            return false;
        }
    }

    function connect({root, key, inventory, read, owned, submit, now = () => performance.now()}) {
        const reservation = join(root, 'im106-client-v1');
        let busy = false;
        let pending;
        const outcome = stage => ({stage, storage:stage === 'changed' ? 'unknown' : 'present'});
        async function reserved() {
            try {
                await fs.lstat(reservation);
                return true;
            } catch (error) {
                if (error.code !== 'ENOENT') throw error;
                return false;
            }
        }
        return async function perform(op, body, signal) {
            if (busy) return outcome('changed');
            busy = true;
            const prior = pending;
            pending = undefined;
            async function check(until) {
                if (await owned() !== true || !await linked(root) || now() >= until) throw Error();
                signal.throwIfAborted();
            }
            const observe = reference => inventory.snapshot(path => read(path, signal), key, reference);
            try {
                await check(Infinity);
                if (op === 'adapter-preview') {
                    if (await reserved()) return outcome('reserved');
                    // The Server must agree with this fixed duration. It cannot choose or extend it.
                    if (!exact(body, 'grant,previewMs,reference') || body.previewMs !== previewMs ||
                        !hex(body.grant)) throw Error();
                    const row = await observe(body.reference);
                    await check(Infinity);
                    const ticket = randomBytes(32).toString('hex');
                    pending = {next:'adapter-reserve', grant:body.grant, ticket, reference:body.reference,
                        group:row.id, stamp:row.stamp, until:now()+previewMs};
                    return {...outcome('preview'), ticket, name:row.name, size:row.size, created:row.created};
                }
                if (!prior || op !== prior.next) return outcome(await reserved() ? 'reserved' : 'changed');
                const validate = async () => {
                    await check(prior.until);
                    const row = await observe(prior.reference);
                    if (row.id !== prior.group || row.stamp !== prior.stamp) throw Error();
                    await check(prior.until);
                };
                if (op === 'adapter-reserve') {
                    if (!exact(body, 'caption,grant,png,text,ticket') || prior.ticket !== body.ticket ||
                        prior.grant !== body.grant) throw Error();
                    const values = [body.text, body.caption, body.png];
                    if (!values.every(v => typeof v === 'string' && !v.includes('\0')) ||
                        createHash('sha256').update(values.join('\0')).digest('hex') !== fixture) throw Error();
                    await validate();
                    // Never clear or take over this claim, including after restart or a lost response.
                    await fs.mkdir(reservation, {mode:0o700});
                    await check(prior.until);
                    pending = {...prior, next:'sendText', text:body.text, png:body.png, caption:body.caption};
                    return {...outcome('prepared'), group:prior.group};
                }

                if (body.session !== 'default' || body.chatId !== prior.group) throw Error();
                const text = op === 'sendText';
                if (text) {
                    if (!exact(body, 'chatId,linkPreview,session,text') || body.text !== prior.text ||
                        body.linkPreview !== false) throw Error();
                } else if (op !== 'sendImage' || !exact(body, 'caption,chatId,file,session') ||
                    body.caption !== prior.caption || !exact(body.file, 'data,filename,mimetype') ||
                    body.file.mimetype !== 'image/png' || body.file.filename !== 'image.png' ||
                    body.file.data !== prior.png) throw Error();
                if (!(await fs.lstat(reservation)).isDirectory()) throw Error();
                await validate();
                const result = await submit(text ? '/api/sendText' : '/api/sendImage', body, signal);
                const receipt = result?.key;
                if (receipt?.remoteJid !== prior.group || receipt.fromMe !== true ||
                    typeof receipt.id !== 'string' || !receipt.id.trim()) throw Error();
                if (text) pending = {...prior, next:'sendImage', textId:receipt.id};
                else if (receipt.id === prior.textId) throw Error();
                return {key:{remoteJid:prior.group, fromMe:true, id:receipt.id}};
            } catch {
                // The client treats a response without a valid key as an uncertain operation.
                return outcome('changed');
            } finally {
                busy = false;
            }
        };
    }
    return {connect, linked, permitted:linked, routes:[
        '/api/intelliman/adapter-preview', '/api/intelliman/adapter-reserve', '/api/sendText', '/api/sendImage'
    ]};
})();
module.exports = adapterTrial;
