// IM-110 (#16), IM-111 (#17). One private TEST selection transfer. No routes, login or delivery.
'use strict';
const {constants, createHmac, createPublicKey, generateKeyPairSync, privateDecrypt, publicEncrypt,
    randomBytes, timingSafeEqual} = require('node:crypto');

const prefix = 'test-sender-v1.';
const duration = 10 * 60 * 1000;
const purpose = 'intelliman/test/sender-a/direct-selection/v1';
const clock = () => ({wall:Date.now(), monotonic:performance.now()});
const unavailable = () => Error('TEST selection unavailable.');
const hex = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
const target = value => typeof value === 'string' && /^[0-9]{1,32}(-[0-9]{1,32})?@g\.us$/.test(value);
const exact = (object, fields) => object && typeof object === 'object' && !Array.isArray(object) &&
    Object.keys(object).length === fields.split(',').length && fields.split(',').every(k => Object.hasOwn(object, k));
const equal = (a, b) => hex(a) && hex(b) && timingSafeEqual(Buffer.from(a, 'hex'), Buffer.from(b, 'hex'));
const der = {type:'spki', format:'der'};
const box = key => ({key, padding:constants.RSA_PKCS1_OAEP_PADDING, oaepHash:'sha256'});

// Never compare timestamps from different clocks. A sleep or a wall-clock correction
// cannot lengthen a window beyond either clock's own ten-minute interval.
function deadline(now) {
    const {wall, monotonic} = now();
    if (!Number.isFinite(wall) || !Number.isFinite(monotonic)) throw unavailable();
    let lastWall = wall;
    let lastMonotonic = monotonic;
    return () => {
        const current = now();
        if (!Number.isFinite(current.wall) || !Number.isFinite(current.monotonic) ||
            current.wall < lastWall || current.monotonic < lastMonotonic ||
            current.wall - wall >= duration || current.monotonic - monotonic >= duration) throw unavailable();
        lastWall = current.wall;
        lastMonotonic = current.monotonic;
    };
}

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
function sender({inventory, key, read, owned, authorized, now = clock, diagnose = () => {}}) {
    let phase = 'ready';
    let pending;

    function reject(operation, stage) {
        // A diagnostic cannot change the result or disclose inputs.
        try { diagnose(operation, stage); } catch {}
        return unavailable();
    }

    async function check(grant, checkTime, signal) {
        signal.throwIfAborted();
        checkTime();
        if (!hex(grant) || await authorized(grant) !== true || await owned() !== true) throw unavailable();
        checkTime();
        signal.throwIfAborted();
    }

    function guardedRead(grant, checkTime, signal) {
        return async path => {
            await check(grant, checkTime, signal);
            return read(path, signal);
        };
    }

    async function preview(grant, request, signal) {
        if (phase !== 'ready') throw unavailable();
        phase = 'reading';
        let stage = 'sender-proof';
        try {
            const startLimit = deadline(now);
            await check(grant, startLimit, signal);
            stage = 'request-shape';
            if (!exact(request, 'locator,recipient') || !hex(request.locator)) throw unavailable();
            const {locator, recipient:encoded} = request;
            const publicKey = recipient(encoded);
            const get = guardedRead(grant, startLimit, signal);
            stage = 'linked-inventory';
            const rows = await inventory.observe(get, key);
            stage = 'saved-selection-match';
            const matches = rows.filter(row => !row.reason && hex(row.binding) &&
                equal(locator, proof(row.binding, 'locate', encoded)));
            if (matches.length !== 1) throw unavailable();
            const binding = matches[0].binding;
            await check(grant, startLimit, signal);
            stage = 'stable-group-readback';
            const row = await inventory.snapshot(get, key, prefix + binding);
            await check(grant, startLimit, signal);
            if (phase !== 'reading' || !target(row.id) || !hex(row.stamp)) throw unavailable();
            const ticket = randomBytes(32).toString('hex');
            const visible = display(row);
            const tag = proof(binding, 'preview', encoded, ticket, visible);
            pending = {grant, binding, ticket, tag, publicKey, stamp:row.stamp, checkTime:deadline(now)};
            phase = 'pending';
            return {...visible, ticket, tag};
        } catch {
            throw reject('preview', stage);
        }
    }

    async function release(grant, decision, signal) {
        const prior = pending;
        phase = 'closed';
        pending = undefined;
        let stage = 'operator-decision';
        try {
            if (!prior || !equal(prior.grant, grant) || !exact(decision, 'approval,ticket') ||
                !equal(prior.ticket, decision.ticket) ||
                !equal(decision.approval, proof(prior.binding, 'approve', prior.tag))) throw unavailable();
            stage = 'stable-group-readback';
            await check(grant, prior.checkTime, signal);
            const row = await inventory.snapshot(guardedRead(grant, prior.checkTime, signal), key, prefix + prior.binding);
            if (!target(row.id) || !equal(row.stamp, prior.stamp)) throw unavailable();
            // Seal only the matched address and its binding to this specific operator comparison.
            const data = Buffer.from(JSON.stringify({id:row.id, tag:proof(prior.binding, 'result', prior.tag, row.id)}));
            const sealed = publicEncrypt(box(prior.publicKey), data).toString('base64');
            await check(grant, prior.checkTime, signal);
            return sealed;
        } catch {
            throw reject('release', stage);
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
    let checkTime = deadline(now);
    let ticket, tag;

    function compare(row) {
        if (state !== 'requested') throw unavailable();
        state = 'closed';
        checkTime();
        if (!exact(row, 'created,name,size,tag,ticket') || !hex(row.ticket) ||
            !equal(row.tag, proof(binding, 'preview', encoded, row.ticket, display(row)))) throw unavailable();
        ticket = row.ticket;
        tag = row.tag;
        checkTime = deadline(now);
        state = 'compared';
        return display(row);
    }

    function decide(confirmed) {
        if (state !== 'compared') throw unavailable();
        state = 'closed';
        checkTime();
        if (confirmed !== true) throw unavailable();
        state = 'approved';
        return {ticket, approval:proof(binding, 'approve', tag)};
    }

    async function consume(sealed) {
        if (state !== 'approved') throw unavailable();
        state = 'closed';
        try {
            checkTime();
            if (typeof sealed !== 'string' || !/^[A-Za-z0-9+/]{512}$/.test(sealed)) throw unavailable();
            const result = JSON.parse(privateDecrypt(box(pair.privateKey), Buffer.from(sealed, 'base64')));
            if (!exact(result, 'id,tag') || !target(result.id) ||
                !equal(result.tag, proof(binding, 'result', tag, result.id))) throw unavailable();
            checkTime();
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
