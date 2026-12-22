'use strict';

// IM-108 (#14). Optional, private TEST rehearsal prefilter. The released reader
// still authenticates and parses the unchanged provider event on its normal URL.
const crypto = require('node:crypto');
const http = require('node:http');
const {select} = require('../../poc/whatsapp-reader.cjs');

const route = '/events/whatsapp/reader';
const maxBody = 2 * 1024 * 1024;
const maxWindowSeconds = 30 * 60;

function checked(raw, now) {
    if (!raw || Object.getPrototypeOf(raw) !== Object.prototype ||
        Object.keys(raw).sort().join(',') !== 'challenge,expires,group,since' ||
        typeof raw.group !== 'string' || !/^\d{1,32}(-\d{1,32})?@g\.us$/.test(raw.group) ||
        typeof raw.challenge !== 'string' || !/^[a-f0-9]{12}$/.test(raw.challenge) ||
        !Number.isSafeInteger(raw.since) || !Number.isSafeInteger(raw.expires) ||
        raw.since < now || raw.since > now + 60 || raw.expires - raw.since < 15 ||
        raw.expires - raw.since > maxWindowSeconds) {
        throw Error('Expected one future, bounded TEST reader rehearsal.');
    }
    return Object.freeze({...raw});
}

function gate(env, forward, clock = () => Date.now() / 1000, elapsed = () => performance.now() / 1000) {
    if (env.stage !== 'TEST' || typeof env.key !== 'string' || !/^[!-~]{32,128}$/.test(env.key)) {
        throw Error('Expected a private TEST reader guard.');
    }
    const opened = clock();
    const plan = checked(env.plan, opened);
    // A backwards wall-clock correction cannot extend the posting window.
    const cutoff = elapsed() + (plan.expires - opened);
    const tokens = new Set();
    const providerIds = new Set();
    const records = [];
    let completed = 0;
    let uncertain = false;
    let delivering = false;
    async function offer(bytes, algorithm, mac) {
        const now = clock();
        if (uncertain || now < plan.since || now >= plan.expires || elapsed() >= cutoff || tokens.size === 2) return 410;
        if (!Buffer.isBuffer(bytes) || bytes.length < 1 || bytes.length > maxBody ||
            algorithm !== 'sha512' || typeof mac !== 'string' || !/^[a-fA-F0-9]{128}$/.test(mac)) return 404;
        const got = Buffer.from(mac, 'hex');
        const wanted = crypto.createHmac('sha512', env.key).update(bytes).digest();
        if (!crypto.timingSafeEqual(got, wanted)) return 404;

        let picked;
        try {
            picked = select(JSON.parse(bytes), plan.group, plan.challenge, plan.since);
        } catch {
            return 204;
        }
        if (!picked || picked.result.timestamp >= plan.expires || picked.result.timestamp > now + 5 ||
            tokens.has(picked.kind) || providerIds.has(picked.result.messageId)) return 204;

        if (delivering) return 409;
        // Claim before I/O. An uncertain outcome is never resent.
        delivering = true;
        tokens.add(picked.kind);
        providerIds.add(picked.result.messageId);
        const record = { kind:picked.kind, providerId:picked.result.messageId, timestamp:picked.result.timestamp,
            imagePath:picked.path ?? null, contentType:picked.type ?? null, acknowledged:false };
        records.push(record);
        try {
            if (await forward(bytes, mac) !== 204) throw Error('Unconfirmed handoff.');
            completed += 1;
            record.acknowledged = true;
            return 204;
        } catch {
            uncertain = true;
            return 503;
        } finally {
            delivering = false;
        }
    }
    return {
        offer,
        receipt: () => records.map(row=>({...row})),
        status: () => ({ attempted: tokens.size, listenerAcknowledged: completed, uncertain })
    };
}

function matchOperator(supplied, expected) {
    if (typeof supplied !== 'string' || !supplied.startsWith('Bearer ') || supplied.length !== expected.length + 7 ||
        !/^[!-~]+$/.test(supplied.slice(7))) return false;
    return crypto.timingSafeEqual(Buffer.from(supplied.slice(7),'ascii'),Buffer.from(expected,'ascii'));
}

function bind(env, port = 8088) {
    if (typeof env.operator !== 'string' || !/^[!-~]{32,128}$/.test(env.operator) || env.operator===env.key) {
        throw Error('Expected a separate reader operator credential.');
    }
    const filter = gate(env, async (body, mac) => {
        const response = await fetch('http://127.0.0.1:8080' + route, {
            method: 'POST', body, signal: AbortSignal.timeout(25000), redirect: 'error',
            headers: {'Content-Type':'application/json','X-Webhook-Hmac-Algorithm':'sha512','X-Webhook-Hmac':mac}
        });
        if (response.body) await response.body.cancel();
        return response.status;
    });
    const host = http.createServer(async (req, res) => {
        const end = (code, data) => { res.writeHead(code, {'Cache-Control':'no-store'}); res.end(data); };
        if (req.socket.remoteAddress !== '127.0.0.1') return end(404);
        if (req.method === 'GET' && req.url === '/status') {
            return end(200, JSON.stringify(filter.status()));
        }
        if (req.method === 'GET' && req.url === '/receipt') {
            if (!matchOperator(req.headers.authorization, env.operator)) return end(404);
            return end(200, JSON.stringify(filter.receipt()));
        }
        const length = Number(req.headers['content-length']);
        if (req.method !== 'POST' || req.url !== route || !Number.isSafeInteger(length) || length < 1 ||
            length > maxBody || req.headers['transfer-encoding'] ||
            (req.headers['content-type'] || '').split(';')[0].toLowerCase() !== 'application/json') return end(404);
        try {
            const chunks = [];
            let read = 0;
            for await (const chunk of req) {
                read += chunk.length;
                if (read > length) return end(404);
                chunks.push(chunk);
            }
            if (read !== length) return end(404);
            return end(await filter.offer(Buffer.concat(chunks, read),
                req.headers['x-webhook-hmac-algorithm'], req.headers['x-webhook-hmac']));
        } catch {
            return end(503);
        }
    });
    host.requestTimeout = 35000;
    host.headersTimeout = 5000;
    host.listen(port, '127.0.0.1');
    return host;
}

if (require.main === module) {
    try {
        const stage = process.env.INTELLIMAN_READER_TRIAL_STAGE;
        const raw = process.env.INTELLIMAN_READER_TRIAL;
        const key = process.env.WHATSAPP_READER_WEBHOOK_KEY;
        const operator = process.env.WHATSAPP_READER_OPERATOR_KEY;
        if (typeof raw !== 'string' || raw.length > 512) throw Error();
        bind({ stage, key, operator, plan:JSON.parse(raw) });
    } catch {
        process.stderr.write('Rejected the TEST reader rehearsal scope.\n');
        process.exitCode = 2;
    }
}
module.exports = { bind, checked, gate };
