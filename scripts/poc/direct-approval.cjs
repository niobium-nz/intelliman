// IM-102 #8 / IM-103 #9. Private authorization for one Direct command across a cold restart.
'use strict';
const {createHmac, timingSafeEqual} = require('node:crypto');
const {observe, snapshot} = require('./sender-destinations.cjs');

// Provisional operator window for the lab. Expiry never reopens a reservation.
const lifetime = 30 * 60 * 1000;
const hex = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);
const guid = value => typeof value === 'string' && /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(value) &&
    /[1-9a-f]/.test(value);
const equal = (a,b) => timingSafeEqual(Buffer.from(a),Buffer.from(b));
const content = run => 'Intelliman TEST · ' + run + '\nKia ora 🌿';

function signature(key, run, at, purpose, ...material) {
    if (!Buffer.isBuffer(key) || key.length !== 32 || !guid(run) ||
        !Number.isSafeInteger(at) || at <= 0) throw Error();
    const data = JSON.stringify(['intelliman/test/direct/v1', purpose, run, content(run), at, ...material]);
    return createHmac('sha256',key).update(data).digest('hex');
}

// Called only on the private side for a previously confirmed preview. No raw address,
// selection, participant data or text needs to cross the restart in this record.
function seal(key, run, reference, stamp, at = Date.now()) {
    if (typeof reference !== 'string' || !/^test-sender-v1\.[0-9a-f]{64}$/.test(reference) || !hex(stamp)) throw Error();
    const target = signature(key,run,at,'target',reference);
    const audience = signature(key,run,at,'audience',target,stamp);
    return Object.freeze({at,target,audience});
}

function validAt(now, at) {
    return Number.isSafeInteger(now) && Number.isSafeInteger(at) && at > 0 && now >= at && now - at < lifetime;
}

async function approvedGroup(read, key, run, approval) {
    if (!approval || !hex(approval.target) || !hex(approval.audience)) throw Error();
    const {at,target,audience} = approval;
    const matches = [];
    // Derive a private selector from fresh eligibility results, then independently
    // verify the current audience. Never put group details in the queued payload.
    for (const entry of await observe(read,key)) {
        if (entry.reason !== null || !hex(entry.binding)) continue;
        const reference = 'test-sender-v1.' + entry.binding;
        if (equal(target,signature(key,run,at,'target',reference))) matches.push(reference);
    }
    if (matches.length !== 1) throw Error();
    const row = await snapshot(read,key,matches[0]);
    if (!equal(audience,signature(key,run,at,'audience',target,row.stamp))) throw Error();
    return row.id;
}

module.exports = {approvedGroup, content, guid, seal, validAt};
