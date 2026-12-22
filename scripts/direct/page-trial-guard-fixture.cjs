'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const {EventEmitter} = require('node:events');
const {Readable} = require('node:stream');
const Module = require('node:module');
const os = require('node:os');
const path = require('node:path');

async function exercise() {
    const chunks = [];
    for await (const chunk of process.stdin) chunks.push(chunk);
    const scripts = JSON.parse(Buffer.concat(chunks).toString('utf8'));
    const root = await fs.mkdtemp(path.join(os.tmpdir(), 'intelliman-trial-'));
    try {
        const marker = '.page-trial-' + 'a'.repeat(64);
        const secret = 'a'.repeat(64);
        const photo = {session: 'default', chatId: '111@g.us', caption: 'original caption', file: {
            mimetype: 'image/jpeg', filename: 'image.jpg', data: Buffer.from([255, 216, 255, 1]).toString('base64')
        }};
        let sent = 0;
        function runtime(script, lost = false) {
            // Load the actual pinned guard in a fresh module. Substitute only the
            // private mount for a disposable directory; no listener or WAHA is used.
            const original = path.join(__dirname, 'guard.cjs');
            const instance = new Module(original, module);
            instance.filename = original;
            instance._compile(script.replace("'/mnt/sender/" + marker + "'", JSON.stringify(path.join(root, marker))), original);
            return instance.exports.handler({secret, worker: true, start: () => {}, ready: () => true,
                verify: async () => {}, vendor: async (endpoint, method) => {
                    if (endpoint === '/api/sessions/default') {
                        return Response.json({name: 'default', status: 'WORKING'});
                    }
                    assert.equal(method, 'POST');
                    assert.equal(endpoint, '/api/sendImage');
                    assert.equal(await fs.readFile(path.join(root, marker), 'utf8'), 'attempted');
                    sent++;
                    if (lost) throw new Error('Synthetic vendor response lost');
                    return Response.json({key: {remoteJid: '111@g.us', fromMe: true, id: 'synthetic'}});
                }});
        }
        async function call(handler, endpoint, payload) {
            const req = Readable.from([JSON.stringify(payload)]);
            Object.assign(req, {url: endpoint, method: 'POST', headers: {
                'x-api-key': secret, 'content-type': 'application/json'
            }});
            const res = new EventEmitter();
            res.writeHead = code => { res.code = code; return res; };
            res.end = () => {};
            await handler(req, res);
            return res.code;
        }
        const first = runtime(scripts.valid, true);
        assert.equal(await call(runtime(scripts.expired), '/api/sendImage', photo), 422);
        assert.equal(await call(first, '/api/sendText',
            {session: 'default', chatId: '111@g.us', text: 'something', linkPreview: false}), 422);
        assert.equal(await call(first, '/api/sendImage', {...photo, caption: 'changed'}), 422);
        assert.equal(await call(first, '/api/sendImage', {...photo, file: {...photo.file,
            data: Buffer.from([255, 216, 255, 2]).toString('base64')}}), 422);
        assert.deepEqual(await fs.readdir(root), []);
        const attempts = await Promise.allSettled([call(first, '/api/sendImage', photo), call(first, '/api/sendImage', photo)]);
        assert.ok(attempts.every(receipt => receipt.status === 'rejected'));
        assert.equal(sent, 1);
        await assert.rejects(call(runtime(scripts.valid), '/api/sendImage', photo), /EEXIST/);
        assert.equal(sent, 1);
        assert.deepEqual(await fs.readdir(root), [marker]);
    } finally {
        await fs.rm(root, {recursive: true, force: true});
    }
    console.log('One exact TEST photo attempt survived a lost response and restart.');
}
exercise().catch(error => { console.error(error); process.exitCode = 1; });
