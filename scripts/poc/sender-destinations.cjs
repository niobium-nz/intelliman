// IM-101 #7, IM-102 #8. A private TEST observation. No mutations or delivery API.
'use strict';

const senderDestinations = (() => {
    const {createHmac, timingSafeEqual} = require('node:crypto');

    function address(value) {
        if (typeof value !== 'string' || !/^\d+@(c\.us|s\.whatsapp\.net|lid)$/.test(value)) return null;
        return value.replace(/@s\.whatsapp\.net$/, '@c.us');
    }

    function administrator(row) {
        return row.admin === 'admin' || row.admin === 'superadmin' ||
            row.isAdmin === true || row.isSuperAdmin === true;
    }

    function aliases(row) {
        return [row?.id, row?.phoneNumber, row?.lid].map(address).filter(Boolean);
    }

    function eligibility(group, account) {
        if (group.isCommunity || group.isCommunityAnnounce) return 'community';
        if (!Array.isArray(group.participants)) return 'membership';
        const members = group.participants;
        const self = members.filter(row => aliases(row).some(id => account.has(id)));
        if (self.length !== 1) return 'membership';
        if (group.announce !== false && !administrator(self[0])) return 'restricted';

        // A phone number and LID on one participant never count as two administrators.
        const seen = new Set();
        const admins = [];
        for (const row of members) {
            const ids = [...new Set(aliases(row))].sort();
            if (!ids.length || ids.some(id => seen.has(id))) return 'membership';
            for (const id of ids) seen.add(id);
            if (administrator(row)) admins.push(ids.join('/'));
        }
        if (admins.length < 2) return 'administrators';
        return admins.sort();
    }

    function account(me) {
        const identity = address(me?.id);
        if (!identity) throw Error('Sender unavailable.');
        return {identity, ids: new Set([identity, address(me.lid)].filter(Boolean))};
    }

    function displayKey(name) {
        // Keep joiners and emoji selectors in the visible label but never rely on them for identity.
        return name.replace(/\p{Default_Ignorable_Code_Point}/gu, '').normalize('NFKC')
            .replace(/[\s\u2800]+/g, ' ').trim();
    }

    function options(groups, me, key) {
        if (!groups || typeof groups !== 'object' || !Buffer.isBuffer(key) || key.length !== 32) throw Error();
        const current = account(me);
        const rows = Object.values(groups);
        const seen = new Set();
        const duplicates = new Set();
        for (const row of rows) {
            if (seen.has(row?.id)) duplicates.add(row?.id);
            seen.add(row?.id);
        }
        const entries = rows.map(group => {
            // Compare display names as shown in the selector. Never let a title reorder the metadata.
            const name = typeof group?.subject === 'string' && group.subject.trim() && group.subject.length <= 256
                && !/[\p{Cc}\p{Bidi_Control}]/u.test(group.subject) && displayKey(group.subject)
                ? group.subject.trim().normalize('NFC').replace(/\s+/g, ' ') : null;
            const size = Array.isArray(group?.participants) ? group.participants.length : null;
            const created = Number.isSafeInteger(group?.creation) && group.creation > 0 && group.creation <= 253402300799
                ? group.creation : null;
            const valid = name && typeof group.id === 'string' && /^\d+(-\d+)?@g\.us$/.test(group.id)
                && !duplicates.has(group.id);
            const result = valid ? eligibility(group, current.ids) : 'unsupported';
            if (typeof result === 'string') return {name, size, created, reason: result, binding: null};
            // A private environment setting for the operator's inventory. Recompute before use.
            // Bind the sender, exact group, title, posting restriction and observed administrators.
            const material = JSON.stringify(['intelliman/test/sender-a/v1', current.identity, group.id, group.subject,
                group.announce, result]);
            const binding = createHmac('sha256', key).update(material).digest('hex');
            return {name, size, created, reason: null, binding};
        });
        const labels = new Map();
        for (const row of entries) {
            if (!row.name) continue;
            const label = JSON.stringify([displayKey(row.name), row.size, row.created]);
            const other = labels.get(label);
            if (other) {
                // An ineligible namesake still makes an otherwise eligible choice ambiguous.
                for (const item of [other, row]) {
                    item.reason ??= 'ambiguous';
                    item.binding = null;
                }
            } else {
                labels.set(label, row);
            }
        }
        // Keep the private addresses in the same snapshot as the eligibility results.
        // Only observe() can supply the public selector, and it never returns these rows.
        return {entries, rows};
    }

    async function inventory(get, key) {
        async function sender() {
            const status = await get('/api/sessions/default');
            if (status?.name !== 'default' || status.status !== 'WORKING') throw Error('Sender unavailable.');
            return get('/api/sessions/default/me');
        }
        const me = await sender();
        const before = account(me);
        // NOWEB without the optional history store returns the complete map when limit is absent.
        const groups = await get('/api/default/groups');
        const total = await get('/api/default/groups/count');
        const after = account(await sender());
        if (after.identity !== before.identity || after.ids.size !== before.ids.size ||
            [...before.ids].some(id => !after.ids.has(id))) throw Error('Sender changed.');
        const result = options(groups, me, key);
        if (total?.count !== result.entries.length) throw Error('Group inventory changed.');
        return result;
    }

    async function observe(get, key) {
        return (await inventory(get, key)).entries;
    }

    // For a private sender only. Never return this result through the operator API.
    async function snapshot(get, key, reference) {
        const prefix = 'test-sender-v1.';
        try {
            if (typeof reference !== 'string' || reference.length !== prefix.length + 64 ||
                !reference.startsWith(prefix) || !/^[0-9a-f]{64}$/.test(reference.slice(prefix.length))) throw Error();
            const expected = Buffer.from(reference.slice(prefix.length), 'hex');
            const {entries, rows} = await inventory(get, key);
            let found;
            for (const [index, entry] of entries.entries()) {
                if (entry.reason !== null || !entry.binding ||
                    !timingSafeEqual(expected, Buffer.from(entry.binding, 'hex'))) continue;
                if (found !== undefined) throw Error();
                const row = rows[index];
                const audience = row.participants.map(member => [...new Set(aliases(member))].sort().join('/')).sort();
                const stamp = createHmac('sha256', key).update(JSON.stringify([entry.binding, entry.created, audience])).digest('hex');
                found = {id:row.id, name:entry.name, size:entry.size, created:entry.created, stamp};
            }
            if (!found) throw Error();
            return found;
        } catch {
            // Neither provider errors nor the selection may enter a caller's failure report.
            throw Error('TEST destination unavailable.');
        }
    }

    async function resolve(get, key, reference) {
        return (await snapshot(get, key, reference)).id;
    }

    return {observe, resolve, snapshot};
})();

module.exports = senderDestinations;
