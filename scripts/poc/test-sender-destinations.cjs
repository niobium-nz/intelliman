'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const {randomBytes} = require('node:crypto');
const {observe, resolve} = require('./sender-destinations.cjs');

const key = randomBytes(32);
const me = {id: '100@c.us', lid: '900@lid'};
const ordinary = {id: '900@lid', phoneNumber: '100@s.whatsapp.net', admin: null};
const participants = [ordinary, {id: '201@lid', admin: 'admin'}, {id: '202@lid', admin: 'superadmin'}];
const group = {id: '123-456@g.us', subject: 'Private TEST', participants, creation: 1711111111, announce: false};

function provider(rows = [group], settings = {}) {
    let reads = 0;
    const paths = [];
    return {paths, get: async path => {
        paths.push(path);
        switch (path) {
            case '/api/sessions/default':
                return {name: settings.session || 'default', status: reads ? settings.last || 'WORKING' : settings.first || 'WORKING'};
            case '/api/sessions/default/me':
                return reads++ ? settings.after || me : settings.me || me;
            case '/api/default/groups':
                return rows;
            case '/api/default/groups/count':
                return {count: settings.count ?? Object.keys(rows).length};
            default:
                assert.fail('Only fixed, read-only sender inventory requests are allowed.');
        }
    }};
}

test('read the full NOWEB map, compare count and retain unavailable and duplicate names', async () => {
    const data = Array.from({length: 753}, (_, i) => ({...group, id: (1200+i)+'@g.us', subject: 'TEST '+(i%750)}));
    for (const i of [750,751,752]) data[i].creation++;
    data[600].isCommunity = true;
    data[700].participants = [];
    const {get, paths} = provider(Object.fromEntries(data.map(row => [row.id, row])));
    const result = await observe(get, key);
    assert.equal(result.length, 753);
    assert.equal(result[600].reason, 'community');
    assert.equal(result[700].reason, 'membership');
    assert.equal(result[0].name, result[750].name);
    assert.notEqual(result[0].binding, result[750].binding);
    assert.equal(result[752].size, 3);
    assert.equal(result[752].created, group.creation + 1);
    assert.equal(new Set(result.filter(r => r.binding).map(r => r.binding)).size, 751);
    assert.doesNotMatch(JSON.stringify(result), /@|participants|phoneNumber|superadmin/);
    assert.deepEqual(paths, ['/api/sessions/default', '/api/sessions/default/me', '/api/default/groups',
        '/api/default/groups/count', '/api/sessions/default', '/api/sessions/default/me']);
});

test('invisible characters cannot create a blank or distinguish otherwise identical choices', async () => {
    const row = (id, subject, change) => ({...group, id:id+'@g.us', subject, ...change});
    for (const blank of ['\u200B', ' \u200C\uFE0F ', '\u2800', '\u3164']) {
        const [entry] = await observe(provider([row(1, blank)]).get, key);
        assert.equal(entry.reason, 'unsupported');
        assert.equal(entry.binding, null);
    }
    const title = 'Team';
    for (const label of [title, 'Te\u200Bam', 'Te\u200Dam', 'Team\uFE0F', '\uFF34eam', ' Team ']) {
        const result = await observe(provider([row(1, title), row(2, label), row(3, title)]).get, key);
        assert.ok(result.every(item => item.binding === null && item.reason === 'ambiguous'));
    }
    const [original, denied] = await observe(provider([row(1, title), row(2, 'Te\u200Bam', {announce:true})]).get, key);
    assert.equal(original.reason, 'ambiguous');
    assert.equal(denied.reason, 'restricted');
    assert.equal(original.binding, null);
    const one = async label => (await observe(provider([row(1, label)]).get, key))[0];
    const decorated = await one('Te\u200Bam');
    assert.equal(decorated.name, 'Te\u200Bam');
    assert.notEqual(decorated.binding, (await one(title)).binding);
    const originalChoice = (await one(title)).binding;
    assert.ok(originalChoice);
    const refresh = await observe(provider([row(1, title), row(2, 'Te\u200Bam')]).get, key);
    assert.ok(refresh.every(entry => !entry.binding && entry.reason === 'ambiguous'));
});

test('invalid inventory, wrong session, incomplete count and account change fail closed', async () => {
    for (const change of [{session: 'reader'}, {first: 'STOPPED'}, {last: 'SCAN_QR_CODE'}, {me: {}},
        {count: 2}, {count: '1'}, {after: {id: '101@c.us'}}, {after: {...me, lid: '901@lid'}}]) {
        const {get, paths} = provider([group], change);
        await assert.rejects(observe(get, key));
        if (change.session || change.first || change.me) assert.ok(!paths.includes('/api/default/groups'));
    }
    await assert.rejects(observe(provider().get, Buffer.alloc(0)));
    await assert.rejects(observe(provider('invalid').get, key));
    assert.deepEqual(await observe(provider([]).get, key), []);
});

test('show each reason and require independent, unambiguous administrator records', async () => {
    const variants = [
        ['membership', {participants: undefined}], ['membership', {participants: participants.slice(1)}],
        ['membership', {participants: [...participants, {id: me.id}]}],
        ['membership', {participants: [...participants, {id: '333@lid', phoneNumber: '100@c.us'}]}],
        ['membership', {participants: [...participants, {id: '201@lid', admin: 'admin'}]}],
        ['membership', {participants: [...participants, null]}],
        ['administrators', {participants: [ordinary, {...participants[1], phoneNumber: '222@c.us'}]}],
        ['restricted', {announce: true}], ['restricted', {announce: undefined}],
        ['community', {isCommunityAnnounce: true}], ['community', {isCommunity: true}],
        ['unsupported', {subject: ' '}], ['unsupported', {id: 'outside'}], ['unsupported', {subject: 'x'.repeat(257)}],
        ['unsupported', {subject: 'TEST\u202Eabc'}], ['unsupported', {subject: 'TEST\nhidden'}]
    ];
    for (const [reason, change] of variants) {
        const [entry] = await observe(provider([{...group, ...change}]).get, key);
        assert.equal(entry.reason, reason);
        assert.equal(entry.binding, null);
    }
    const repeated = await observe(provider([null, {}, group, group]).get, key);
    assert.ok(repeated.every(row => row.reason === 'unsupported' && !row.binding));
});

test('admins may post in announce-only groups, ordinary members may post in open groups', async () => {
    for (const role of [{isAdmin: true}, {isSuperAdmin: true}, {admin: 'admin'}, {admin: 'superadmin'}]) {
        const [row] = await observe(provider([{...group, announce: true, participants:
            [{id:'100@s.whatsapp.net', ...role}, participants[1]]}]).get, key);
        assert.match(row.binding, /^[0-9a-f]{64}$/);
    }
    const [ordinaryRow] = await observe(provider().get, key);
    assert.equal(ordinaryRow.reason, null);
});

test('the private binding changes with the group, subject, administrators, restrictions, sender or deployment', async () => {
    const one = async (change, secret = key, settings = {}) =>
        (await observe(provider([{...group, ...change}], settings).get, secret))[0].binding;
    const initial = await one({});
    const [renamed] = await observe(provider([{...group, subject:' Private  TEST '}]).get, key);
    assert.equal(renamed.name, group.subject);
    assert.notEqual(renamed.binding, initial);
    assert.equal(initial, await one({participants: [...participants].reverse()}));
    for (const changed of [await one({subject: 'Renamed'}), await one({id:'456@g.us'}), await one({}, randomBytes(32)),
        await one({participants: [ordinary, participants[1], {id:'203@lid',admin:'admin'}]}),
        await one({participants: [{...ordinary,admin:'admin'}, ...participants.slice(1)], announce:true}),
        await one({participants: [{id:'300@c.us'}, ...participants.slice(1)]}, key, {me:{id:'300@c.us'},after:{id:'300@c.us'}})]) {
        assert.ok(changed && changed !== initial);
    }
});

async function exported() {
    const [row] = await observe(provider().get, key);
    return 'test-sender-v1.' + row.binding;
}

test('resolve a saved TEST export against a new working session and the complete current map', async () => {
    const reference = await exported();
    const other = {...group, id:'999@g.us', subject:'Other'};
    const map = {[other.id]:other, [group.id]:{...group, participants:[...participants].reverse()}};
    const {get, paths} = provider(map);
    assert.equal(await resolve(get, key, reference), group.id);
    assert.deepEqual(paths, ['/api/sessions/default', '/api/sessions/default/me', '/api/default/groups',
        '/api/default/groups/count', '/api/sessions/default', '/api/sessions/default/me']);
    assert.ok((await observe(get, key)).every(row => !Object.hasOwn(row, 'id') && !Object.hasOwn(row, 'participants')));
    delete map[group.id];
    await assert.rejects(resolve(get, key, reference), /TEST destination unavailable/);
});

test('refuse malformed files or raw group addresses before any inventory request', async () => {
    const reference = await exported();
    const {get, paths} = provider();
    for (const value of [null, undefined, 1, [reference], Buffer.from(reference), group.id, reference.slice(15),
        ' '+reference, reference+'\n', reference+'\0', reference+reference, reference.slice(0,-1),
        reference.replace('v1.', 'v2.'), reference.replace('v1.', 'v1/'), reference.slice(0,-1)+'G']) {
        await assert.rejects(resolve(get, key, value), /^Error: TEST destination unavailable\.$/);
    }
    assert.deepEqual(paths, []);
});

test('refuse stale exports, changed roles, ambiguous names and incomplete or unstable snapshots', async () => {
    const reference = await exported();
    const altered = reference.slice(0,-1)+(reference.endsWith('f') ? 'e' : 'f');
    const reject = async (source, secret = key, file = reference) =>
        assert.rejects(resolve(source.get, secret, file), /^Error: TEST destination unavailable\.$/);
    await reject(provider(), key, altered);
    await reject(provider(), randomBytes(32));
    await reject(provider([group, group]));
    await reject(provider([group, {...group, id:'456@g.us', subject:'Private\u200B TEST'}]));
    for (const change of [{id:'455@g.us'}, {subject:'Renamed'}, {isCommunity:true}, {announce:true},
        {participants:participants.slice(0,2)}, {participants:[ordinary,participants[1],{id:'209@lid',admin:'admin'}]}]) {
        await reject(provider([{...group,...change}]));
    }
    for (const change of [{session:'other'}, {first:'STARTING'}, {last:'SCAN_QR_CODE'}, {count:2},
        {after:{id:'700@c.us'}}, {me:{id:'800@c.us', lid:me.lid}, after:{id:'800@c.us', lid:me.lid}}]) {
        await reject(provider([group], change));
    }
    await reject({get:async () => { throw Error('Raw provider body ' + reference); }});
});
