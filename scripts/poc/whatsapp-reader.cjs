// F08 only. Run in the private, logging-disabled NOWEB container with a dedicated TEST reader.
// Input is a private group name and challenge on stdin. Pipe stdout only to the isolated Edge lab.
'use strict';
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');

function source(groups, me, name) {
    assert(typeof name === 'string' && name.trim() && name.length <= 128);
    const matches = Object.values(groups).filter(group => group.subject === name);
    assert.equal(matches.length, 1);
    const group = matches[0];
    assert.match(group.id, /^\d+(-\d+)?@g\.us$/);
    const normalize = id => id?.replace(/@s\.whatsapp\.net$/, '@c.us');
    const reader = new Set([me.id, me.lid].filter(Boolean).map(normalize));
    const rows = group.participants.filter(person =>
        [person.id, person.phoneNumber].some(id => reader.has(normalize(id))));
    assert.equal(rows.length, 1);
    assert(!rows[0].admin && !rows[0].isAdmin && !rows[0].isSuperAdmin);
    return group.id;
}

function select(event, group, nonce, since) {
    const p = event.payload;
    if (event.session !== 'default' || event.event !== 'message' || !p || p.from !== group || p.fromMe !== false
        || typeof p.id !== 'string' || !p.id.trim() || !Number.isSafeInteger(p.timestamp)
        || p.timestamp < since || p.replyTo || p.isGroupStatus) return;
    const result = {groupId: group, messageId: p.id, fromMe: false, timestamp: p.timestamp, text: p.body, photo: null};
    if (p.body === 'Intelliman text ' + nonce && p.hasMedia === false && !p.media) {
        return {kind: 'text', result};
    }
    if (p.body !== 'Intelliman photo ' + nonce || p.hasMedia !== true) return;
    const photo = p._data?.message?.imageMessage;
    const key = p._data?.key;
    assert(photo && photo.caption === p.body && !photo.viewOnce);
    assert(key && key.remoteJid === group && key.fromMe === false);
    assert.match(key.id, /^[0-9A-Za-z_-]{1,180}$/);
    assert(['image/jpeg', 'image/png'].includes(p.media?.mimetype) && photo.mimetype === p.media.mimetype);
    const url = new URL(p.media.url);
    assert(['http://localhost:3000', 'http://127.0.0.1:3000'].includes(url.origin));
    assert(!url.username && !url.password && !url.search && !url.hash);
    const extensions = photo.mimetype === 'image/png' ? ['png'] : ['jpg', 'jpeg'];
    assert(extensions.some(ext => url.pathname === '/api/files/default/' + key.id + '.' + ext));
    return {kind: 'photo', result, path: url.pathname, type: photo.mimetype};
}

async function readPair(groupName, nonce) {
    const WebSocket = require('ws');
    const key = process.env.WAHA_API_KEY;
    assert(key && /^[0-9a-f]{12}$/.test(nonce));
    async function get(path) {
        const r = await fetch('http://127.0.0.1:3000' + path, {
            headers: {'X-Api-Key': key}, signal: AbortSignal.timeout(15000), redirect: 'error'
        });
        assert(r.ok);
        return r;
    }
    const me = await (await get('/api/sessions/default/me')).json();
    const group = source(await (await get('/api/default/groups')).json(), me, groupName);
    // WAHA 2026.11.1 only accepts WebSocket keys in the query. Never print the URL or socket errors.
    const query = new URLSearchParams({session: 'default', events: 'message', 'x-api-key': key});
    const socket = new WebSocket('ws://127.0.0.1:3000/ws?' + query, {followRedirects: false, maxPayload: 2097152});
    const pair = {groupId: group};
    const since = Math.floor(Date.now() / 1000);
    try {
        return await new Promise((resolve, reject) => {
            const deadline = setTimeout(reject, 240000);
            const claimed = new Set();
            socket.on('error', reject);
            socket.on('close', () => { clearTimeout(deadline); reject(); });
            socket.on('open', () => process.stderr.write('LISTENING\n'));
            socket.on('message', async data => {
                try {
                    const selected = select(JSON.parse(data), group, nonce, since);
                    if (!selected || claimed.has(selected.kind)) return;
                    const {kind, result, path, type} = selected;
                    claimed.add(kind);
                    if (kind === 'photo') {
                        const r = await get(path);
                        const chunks = [];
                        let size = 0;
                        for await (const chunk of r.body) {
                            size += chunk.byteLength;
                            assert(size <= 8388608);
                            chunks.push(chunk);
                        }
                        assert(size > 0);
                        result.photo = {contentType: type, bytes: Buffer.concat(chunks).toString('base64')};
                    }
                    pair[kind] = result;
                    if (pair.text && pair.photo) {
                        assert.notEqual(pair.text.messageId, pair.photo.messageId);
                        resolve(pair);
                    }
                } catch { reject(); }
            });
        });
    } finally {
        socket.terminate();
    }
}

if (require.main === module || (require.main === undefined && process.argv[1] === 'f08-reader')) {
    (async () => {
        assert(!process.stdout.isTTY && !process.stdin.isTTY);
        const input = JSON.parse(readFileSync(0, 'utf8'));
        const result = await readPair(input.group, input.nonce);
        process.stdout.write(JSON.stringify(result));
    })().catch(() => {
        process.stderr.write('F08 reader incomplete. Check the session, ordinary membership and test messages.\n');
        process.exitCode = 1;
    });
}
module.exports = {source, select};
