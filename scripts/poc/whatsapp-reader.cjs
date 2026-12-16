// F08 only. Run in the private, logging-disabled NOWEB container with a dedicated TEST reader.
// Private input on stdin: exact group name, optional group ID and challenge. Pipe stdout only to the Edge lab.
'use strict';
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');

function address(value) {
    if (typeof value !== 'string' || !/^\d+@(c\.us|s\.whatsapp\.net|lid)$/.test(value)) return;
    return value.replace(/@s\.whatsapp\.net$/, '@c.us');
}

function exclusion(group, reader) {
    if (typeof group?.subject !== 'string' || !group.subject.trim() || group.subject.length > 128 ||
        typeof group.id !== 'string' || !/^\d+(-\d+)?@g\.us$/.test(group.id)) return 'unsupported';
    const participants = Array.isArray(group.participants) ? group.participants : [];
    const rows = participants.filter(p => [p?.id, p?.phoneNumber, p?.lid].some(id => reader.has(address(id))));
    if (rows.length !== 1) return group.isCommunity ? 'community' : 'unverified';
    const [member] = rows;
    return member.admin || member.isAdmin || member.isSuperAdmin ? 'admin' : null;
}

// Retain every row for the private selector. Never log this list or expose participant records.
function groupOptions(groups, me) {
    const reader = new Set([me.id, me.lid].map(address).filter(Boolean));
    const all = Object.values(groups);
    const names = new Map();
    const ids = new Set();
    const repeated = new Set();
    for (const group of all) {
        names.set(group?.subject, (names.get(group?.subject) || 0) + 1);
        if (ids.has(group?.id)) repeated.add(group?.id);
        ids.add(group?.id);
    }
    return all.map(group => ({
        id: typeof group?.id === 'string' ? group.id : null,
        name: typeof group?.subject === 'string' ? group.subject : null,
        duplicate: names.get(group?.subject) > 1,
        reason: repeated.has(group?.id) ? 'unsupported' : exclusion(group, reader)
    }));
}

function source(groups, me, name, groupId) {
    assert(typeof name === 'string' && name.trim() && name.length <= 128);
    const matches = groupOptions(groups, me).filter(row =>
        row.name === name && (groupId === undefined || row.id === groupId));
    assert.equal(matches.length, 1);
    assert.equal(matches[0].reason, null);
    return matches[0].id;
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

async function readPair({group: groupName, groupId, nonce}) {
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
    const group = source(await (await get('/api/default/groups')).json(), me, groupName, groupId);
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
        const result = await readPair(input);
        process.stdout.write(JSON.stringify(result));
    })().catch(() => {
        process.stderr.write('F08 reader incomplete. Check the session, ordinary membership and test messages.\n');
        process.exitCode = 1;
    });
}
module.exports = {groupOptions, source, select};
