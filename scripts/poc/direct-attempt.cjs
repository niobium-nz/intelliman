// IM-102 #8 / IM-103 #9. Single-use TEST experiment. Only the offline lab supplies a socket.
'use strict';

const {mkdir} = require('node:fs/promises');
const {join} = require('node:path');
const {resolve} = require('./sender-destinations.cjs');

// All authority comes from the private host. Data from the queue cannot select a destination or run.
async function attempt({run, key, reference, root, read, owned, submit}, command, signal) {
    try {
        if (typeof run !== 'string' || !/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(run) ||
            !/[1-9a-f]/.test(run) || !command || Object.keys(command).length !== 2 ||
            command.jobId !== run || command.text !== 'Intelliman TEST · ' + run + '\nKia ora 🌿') return false;
        const text = command.text;
        async function check() {
            signal.throwIfAborted();
            if (await owned() !== true) throw Error();
            signal.throwIfAborted();
        }
        await check();
        const chatId = await resolve(path => read(path, signal), key, reference);
        await check();

        // An empty directory fences this one test across processes. An uncertain attempt
        // is never repeated, even after the claimant dies or the acknowledgement is lost.
        await mkdir(join(root, 'f05-' + run), {mode: 0o700});
        await check();
        const result = await submit({session:'default', chatId, text, linkPreview:false}, signal);
        await check();
        return result?.key?.fromMe === true && result.key.remoteJid === chatId &&
            typeof result.key.id === 'string' && result.key.id.trim().length > 0;
    } catch {
        // No vendor result, group address, key material or provider error leaves the process.
        return false;
    }
}

module.exports = {attempt};
