'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {groupOptions, source, select} = require('./whatsapp-reader.cjs');

const group = '10000-20000@g.us';
const nonce = 'dc5c543fc729';
const incoming = {fromMe: false, id: 'id1', timestamp: 1700000000, from: group, hasMedia: false, body: 'Intelliman text ' + nonce};
const picture = {...incoming, id: 'id2', hasMedia: true, body: 'Intelliman photo ' + nonce,
    media: {url: 'http://127.0.0.1:3000/api/files/default/abc.jpeg', mimetype: 'image/jpeg'},
    _data: {key: {remoteJid: group, id: 'abc', fromMe: false},
        message: {imageMessage: {caption: 'Intelliman photo ' + nonce, mimetype: 'image/jpeg'}}}};
const extract = (payload, overrides = {}) =>
    select({session: 'default', event: 'message', payload, ...overrides}, group, nonce, 1700000000);

test('exactly one named group containing the non-admin reader', () => {
    const me = {id: '100@c.us', lid: '900@lid'};
    const record = {subject: 'test', id: group, participants: [{id: '100@s.whatsapp.net', admin: null}]};
    assert.equal(source([record], me, 'test'), group);
    assert.equal(source({[group]: {...record, participants: [{id: me.lid, admin: null}]}}, me, 'test'), group);
    for (const list of [[], [record, record], [{...record, id: me.id}], [{...record, participants: [{id: '101@c.us'}]}],
        [{...record, participants: [{id: me.id, admin: 'superadmin'}]}]]) {
        assert.throws(() => source(list, me, 'test'));
    }
});

test('list every group with its eligibility and omit participant details', () => {
    const me = {id: '100@c.us', lid: '900@lid'};
    const record = {id: group, subject: 'test', participants: [{id: '900@lid'}]};
    const groups = {
        first: record,
        second: {...record, id: '2@g.us', participants: [{phoneNumber: '100@s.whatsapp.net', isAdmin: true}]},
        third: {id: '3@g.us', subject: 'community', isCommunity: true, participants: []},
        fourth: {id: '4@g.us', subject: 'other'},
        fifth: {...record, id: 'bad', subject: 'unknown'}
    };
    assert.deepEqual(groupOptions(groups, me), [
        {id: group, name: 'test', duplicate: true, reason: null},
        {id: '2@g.us', name: 'test', duplicate: true, reason: 'admin'},
        {id: '3@g.us', name: 'community', duplicate: false, reason: 'community'},
        {id: '4@g.us', name: 'other', duplicate: false, reason: 'unverified'},
        {id: 'bad', name: 'unknown', duplicate: false, reason: 'unsupported'}
    ]);
    assert.throws(() => source(groups, me, 'test'));
    assert.throws(() => source(groups, me, 'test', '2@g.us'));
    assert.equal(source(groups, me, 'test', group), group);
});

test('bind a duplicate name to the exact ID and recheck both fields on fresh data', () => {
    const me = {id: '100@c.us', lid: '900@lid'};
    const first = {id: group, subject: '同名', participants: [{id: me.id}]};
    const second = {...first, id: '2@g.us', participants: [{lid: me.lid}]};
    for (const list of [[first, second], [second, first]]) {
        assert.equal(source(list, me, first.subject, second.id), second.id);
        assert.throws(() => source(list, me, first.subject));
    }
    for (const id of [null, '', false, 2, [group], second.id]) {
        assert.throws(() => source([first], me, first.subject, id));
    }
    for (const replacement of [
        {subject: 'renamed'}, {participants: []}, {participants: [{id: me.id, isSuperAdmin: true}]},
        {participants: [{id: me.id}, {lid: me.lid}]}
    ]) {
        assert.throws(() => source([first, {...second, ...replacement}], me, first.subject, second.id));
    }
    assert.throws(() => source([first, {...second, id: first.id, subject: 'other'}], me, first.subject, first.id));
});

test('malformed identities never establish ordinary membership', () => {
    const info = {id: group, subject: 'test', participants: [{}]};
    for (const id of [undefined, null, '', 'bad', '123@g.us', 123]) {
        assert.throws(() => source([{...info, participants: [{id}]}], {id}, 'test', group));
    }
    assert.deepEqual(groupOptions([null], {}), [{id: null, name: null, reason: 'unsupported', duplicate: false}]);
});

test('emit only the fields needed for the controlled pair', () => {
    assert.deepEqual(extract({...incoming, participant: 'unused'}).result, {messageId: 'id1', fromMe: false,
        timestamp: incoming.timestamp, groupId: group, text: incoming.body, photo: null});
    assert.equal(extract(picture).path, '/api/files/default/abc.jpeg');
    for (const patch of [{fromMe: true}, {fromMe: null}, {from: '999@g.us'}, {body: 'other'}, {replyTo: {}},
        {from: '100@c.us'}, {timestamp: 1699999999}, {id: ''}, {isGroupStatus: true}]) {
        assert.equal(extract({...incoming, ...patch}), undefined);
    }
    assert.equal(extract(incoming, {session: 'unknown'}), undefined);
    assert.equal(extract(incoming, {event: 'message.any'}), undefined);
});

test('reject URLs outside the selected image, unexpected MIME and view-once content', () => {
    for (const url of ['https://example.org/api/files/default/abc.jpeg', picture.media.url + '?query',
        picture.media.url.replace('abc', 'another'), picture.media.url.replace('default', 'other')]) {
        assert.throws(() => extract({...picture, media: {...picture.media, url}}));
    }
    assert.throws(() => extract({...picture, media: {...picture.media, mimetype: 'image/png'}}));
    const modified = structuredClone(picture);
    modified._data.message.imageMessage.viewOnce = true;
    assert.throws(() => extract(modified));
});
