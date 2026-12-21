// IM-110 #16. Read-only loopback adapter for one TEST Sender A destination transfer.
'use strict';
const selectionTransfer = (() => {
    const fs = require('node:fs/promises');
    const {join} = require('node:path');
    const {sender} = require('../direct/selection.cjs');
    const routes = ['/api/intelliman/selection-preview', '/api/intelliman/selection-release'];
    const exact = (value, keys) => value && !Array.isArray(value) && typeof value === 'object' &&
        Object.keys(value).sort().join(',') === keys;
    const grant = value => typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);

    async function linked(root) {
        try {
            const file = await fs.lstat(join(root, 'noweb/default/creds.json'));
            return file.isFile() && file.size > 0;
        } catch {
            return false;
        }
    }

    function connect({root, key, inventory, read, owned, now}) {
        let operator;
        let busy = false;
        const host = sender({inventory, key, read, now,
            owned:async () => await owned() === true && await linked(root),
            // The existing supervisor accepts requests only from its keyed loopback client.
            // That client must supply the authenticated operator session's grant, not caller input.
            authorized:value => value === operator});
        return async (op, body, signal) => {
            if (busy || !grant(body?.grant)) throw Error('TEST selection unavailable.');
            busy = true;
            try {
                if (op === 'selection-preview' && operator === undefined && exact(body, 'grant,locator,recipient')) {
                    operator = body.grant;
                    return await host.preview(operator, {locator:body.locator, recipient:body.recipient}, signal);
                }
                if (op === 'selection-release' && body.grant === operator && exact(body, 'approval,grant,ticket')) {
                    return {sealed:await host.release(operator, {approval:body.approval, ticket:body.ticket}, signal)};
                }
                throw Error('TEST selection unavailable.');
            } finally {
                busy = false;
            }
        };
    }

    return {connect, linked, permitted:linked, routes};
})();
module.exports = selectionTransfer;
