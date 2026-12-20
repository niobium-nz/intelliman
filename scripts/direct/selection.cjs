// IM-110 (#16), IM-111 (#17). One private TEST selection transfer. No routes, login or delivery.
'use strict';
const {constants, createHmac, createPublicKey, generateKeyPairSync, privateDecrypt, publicEncrypt,
    randomBytes, timingSafeEqual} = require('node:crypto');

const prefix = 'test-sender-v1.';
const duration = 10 * 60 * 1000;
const purpose = 'intelliman/test/sender-a/direct-selection/v1';
// Include time spent asleep and resist backwards wall-clock adjustments.
const clock = () => Math.max(Date.now(), performance.timeOrigin + performance.now());
const unavailable = () => Error('TEST selection unavailable.');
const hex = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
const target = value => typeof value === 'string' && /^[0-9]{1,32}(-[0-9]{1,32})?@g\.us$/.test(value);
const exact = (object, fields) => object && typeof object === 'object' && !Array.isArray(object) &&
    Object.keys(object).length === fields.split(',').length && fields.split(',').every(k => Object.hasOwn(object, k));
const equal = (a, b) => hex(a) && hex(b) && timingSafeEqual(Buffer.from(a, 'hex'), Buffer.from(b, 'hex'));
const der = {type:'spki', format:'der'};
const box = key => ({key, padding:constants.RSA_PKCS1_OAEP_PADDING, oaepHash:'sha256'});

function proof(binding, operation, ...values) {
    if (!hex(binding)) throw unavailable();
    return createHmac('sha256', Buffer.from(binding, 'hex'))
        .update(JSON.stringify([purpose, operation, ...values])).digest('hex');
}

function display(row) {
    return {name:row.name, size:row.size, created:row.created};
}

function recipient(value) {
    if (typeof value !== 'string' || value.length > 640) throw unavailable();
    const key = createPublicKey({...der, key:Buffer.from(value, 'base64')});
    const details = key.asymmetricKeyDetails;
    if (key.asymmetricKeyType !== 'rsa' || details.modulusLength !== 3072 || details.publicExponent !== 65537n ||
        key.export(der).toString('base64') !== value) throw unavailable();
    return key;
}

// Only the existing owner of the linked sender can supply these operations. The selection
// is a locator. The host must authenticate and authorize this operator independently.
function sender({inventory, key, read, owned, authorized, now = clock}) {
    let phase = 'ready';
    let pending;

    async function check(grant, until, signal) {
        signal.throwIfAborted();
        if (!hex(grant) || now() >= until || await authorized(grant) !== true ||
            await owned() !== true || now() >= until) throw unavailable();
        signal.throwIfAborted();
    }

    function guardedRead(grant, until, signal) {
        return async path => {
            await check(grant, until, signal);
            return read(path, signal);
        };
    }

    async function preview(grant, request, signal) {
        if (phase !== 'ready') throw unavailable();
        phase = 'reading';
        try {
            const startLimit = now() + duration;
            await check(grant, startLimit, signal);
            if (!exact(request, 'locator,recipient') || !hex(request.locator)) throw unavailable();
            const {locator, recipient:encoded} = request;
            const publicKey = recipient(encoded);
            const get = guardedRead(grant, startLimit, signal);
            const rows = await inventory.observe(get, key);
            const matches = rows.filter(row => !row.reason && hex(row.binding) &&
                equal(locator, proof(row.binding, 'locate', encoded)));
            if (matches.length !== 1) throw unavailable();
            const binding = matches[0].binding;
            await check(grant, startLimit, signal);
            const row = await inventory.snapshot(get, key, prefix + binding);
            await check(grant, startLimit, signal);
            if (phase !== 'reading' || !target(row.id) || !hex(row.stamp)) throw unavailable();
            const ticket = randomBytes(32).toString('hex');
            const visible = display(row);
            const tag = proof(binding, 'preview', encoded, ticket, visible);
            pending = {grant, binding, ticket, tag, publicKey, stamp:row.stamp, until:now() + duration};
            phase = 'pending';
            return {...visible, ticket, tag};
        } catch {
            throw unavailable();
        }
    }

    async function release(grant, decision, signal) {
        const prior = pending;
        phase = 'closed';
        pending = undefined;
        try {
            if (!prior || !equal(prior.grant, grant) || !exact(decision, 'approval,ticket') ||
                !equal(prior.ticket, decision.ticket) ||
                !equal(decision.approval, proof(prior.binding, 'approve', prior.tag))) throw unavailable();
            await check(grant, prior.until, signal);
            const row = await inventory.snapshot(guardedRead(grant, prior.until, signal), key, prefix + prior.binding);
            if (!target(row.id) || !equal(row.stamp, prior.stamp)) throw unavailable();
            // Seal only the matched address and its binding to this specific operator comparison.
            const data = Buffer.from(JSON.stringify({id:row.id, tag:proof(prior.binding, 'result', prior.tag, row.id)}));
            const sealed = publicEncrypt(box(prior.publicKey), data).toString('base64');
            await check(grant, prior.until, signal);
            return sealed;
        } catch {
            throw unavailable();
        }
    }
    return {preview, release};
}

// Mac side. The original bytes, ephemeral private key and the unsealed mapping never go to a page.
// The sink runs at most once and must keep the mapping off argv, files, logs and terminal output.
function operator(file, alias, sink, now = clock) {
    if (!Buffer.isBuffer(file) || file.length > 82 || typeof alias !== 'string' ||
        !/^[a-z][a-z0-9-]{0,63}$/.test(alias) || typeof sink !== 'function') throw unavailable();
    const match = /^[\x09-\x0d ]*test-sender-v1\.([a-f0-9]{64})[\x09-\x0d ]*$/.exec(file.toString('latin1'));
    if (!match) throw unavailable();
    const binding = match[1];
    const pair = generateKeyPairSync('rsa', {modulusLength:3072});
    const encoded = pair.publicKey.export(der).toString('base64');
    const request = {recipient:encoded, locator:proof(binding, 'locate', encoded)};
    let state = 'requested';
    // Bound initial lookup separately. The sender independently expires its preview at release.
    let until = now() + duration;
    let ticket, tag;

    function compare(row) {
        if (state !== 'requested') throw unavailable();
        state = 'closed';
        if (now() >= until || !exact(row, 'created,name,size,tag,ticket') || !hex(row.ticket) ||
            !equal(row.tag, proof(binding, 'preview', encoded, row.ticket, display(row)))) throw unavailable();
        ticket = row.ticket;
        tag = row.tag;
        until = now() + duration;
        state = 'compared';
        return display(row);
    }

    function decide(confirmed) {
        if (state !== 'compared') throw unavailable();
        state = 'closed';
        if (confirmed !== true || now() >= until) throw unavailable();
        state = 'approved';
        return {ticket, approval:proof(binding, 'approve', tag)};
    }

    async function consume(sealed) {
        if (state !== 'approved') throw unavailable();
        state = 'closed';
        try {
            if (now() >= until || typeof sealed !== 'string' || !/^[A-Za-z0-9+/]{512}$/.test(sealed)) throw unavailable();
            const result = JSON.parse(privateDecrypt(box(pair.privateKey), Buffer.from(sealed, 'base64')));
            if (!exact(result, 'id,tag') || !target(result.id) ||
                !equal(result.tag, proof(binding, 'result', tag, result.id)) || now() >= until) throw unavailable();
            if (await sink(JSON.stringify({[alias]:result.id})) !== true) throw unavailable();
        } catch {
            throw unavailable();
        } finally {
            pair.privateKey = undefined;
        }
    }
    return {request, compare, decide, consume};
}

module.exports = {operator, sender};
