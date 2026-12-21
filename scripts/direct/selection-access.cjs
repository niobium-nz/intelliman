// IM-110 (#16). Restricted TEST supervisor adapter. Only Dispatcher can supply a
// cookie grant and expiry through the API-key-protected loopback connection.
'use strict';
const {lstat} = require('node:fs/promises');
const {join} = require('node:path');

module.exports = function selectionAccess({sender}) {
    const routes = ['/api/intelliman/transfer-preview', '/api/intelliman/transfer-release'];
    const unavailable = () => Error('TEST selection unavailable.');

    async function linked(root) {
        try {
            const folder = join(root, 'noweb/default');
            if (!(await lstat(join(root, 'noweb'))).isDirectory() || !(await lstat(folder)).isDirectory()) return false;
            const creds = await lstat(join(folder, 'creds.json'));
            return creds.isFile() && creds.size > 0;
        } catch {
            return false;
        }
    }

    // Do not forward the supervisor's submit callback. The inventory only uses fixed GETs.
    function connect({root, key, inventory, read, owned, wall = Date.now}) {
        let phase = 'idle';
        let active;
        return async (operation, body, signal) => {
            const preview = operation === 'transfer-preview';
            const prior = active;
            active = undefined;
            try {
                const expected = phase;
                phase = 'closed';
                if (preview ? expected !== 'idle' : expected !== 'pending' || operation !== 'transfer-release')
                    throw unavailable();
                if (preview) phase = 'reading';
                const {grant, expires, input} = body;
                if (Object.keys(body).length !== 3 || typeof grant !== 'string' || !/^[a-f0-9]{64}$/.test(grant) ||
                    !Number.isSafeInteger(expires) || expires <= wall() || expires > wall() + 16 * 60000 ||
                    !await linked(root)) throw unavailable();
                if (preview) {
                    if (expires <= wall() + 11 * 60000) throw unavailable();
                    const service = sender({key, inventory, read, owned,
                        authorized:value => value === grant && wall() < expires});
                    const result = await service.preview(grant, input, signal);
                    if (phase !== 'reading') throw unavailable();
                    active = {service, expires};
                    phase = 'pending';
                    return result;
                }
                if (!prior || expires !== prior.expires) throw unavailable();
                return {sealed:await prior.service.release(grant, input, signal)};
            } catch {
                phase = 'closed';
                throw unavailable();
            }
        };
    }
    return {linked, permitted:linked, connect, routes};
};
