'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {source, select} = require('./whatsapp-reader.cjs');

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
