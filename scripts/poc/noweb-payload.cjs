// IM-102 #8. Run as stdin in the isolated pinned WAHA image. Do not construct a live session.
'use strict';
const assert = require('node:assert/strict');
const {networkInterfaces} = require('node:os');
assert.ok(Object.values(networkInterfaces()).flat().every(item => item.internal));
const {ChattingController} = require('./dist/api/chatting.controller');
const {GroupsController} = require('./dist/api/groups.controller');
const {WhatsappSessionNoWebCore} = require('./dist/core/engines/noweb/session.noweb.core');
const {NowebInMemoryStore} = require('./dist/core/engines/noweb/store/NowebInMemoryStore');
const {MessageTextRequest, MessageImageRequest} = require('./dist/structures/chatting.dto');

const group = '0-0@g.us';
const text = '  Intelliman TEST\nKia ora • pōhutukawa 🌿\n第二行  ';
const caption = 'TEST 📷\nTāmaki Makaurau';
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC', 'base64');
const inline = {mimetype:'image/png', filename:'test.png', data:png.toString('base64')};

async function check() {
    const calls = [];
    const failure = Error('Synthetic socket refusal.');
    let refuse = false;
    let fetches = 0;
    // Retain the pinned controller, engine methods, file decoding and message assembly.
    // Substitute the account lookup, hooks and transport. Never open a WhatsApp socket.
    const session = Object.create(WhatsappSessionNoWebCore.prototype);
    Object.assign(session, {
        store: new NowebInMemoryStore(),
        hooks: {
            activity: {promise: async () => {}},
            message: {sent: {call() {}}},
            wid: {chat: {promise: async id => {
                assert.equal(id, group);
                return id;
            }}}
        },
        fetch: async () => {
            fetches++;
            throw Error('External media is forbidden in this experiment.');
        },
        sock: {
            async sendMessage(id, payload) {
                assert.equal(id, group);
                calls.push(payload);
                if (refuse) throw failure;
                return {acceptedByStub: true};
            }
        }
    });
    const controller = new ChattingController({
        async getWorkingSession(name) {
            assert.equal(name, 'default');
            return session;
        }
    });
    // Exercise the vendor's group and count methods against an in-memory socket.
    // A saved export must resolve again before each payload can reach the chat controller.
    const groups = new GroupsController({});
    const key = require('node:crypto').randomBytes(32);
    const me = {id:'100@c.us'};
    const selected = {id:group, subject:'TEST', announce:false, participants:[
        {...me, admin:'admin'}, {id:'200@lid', admin:'superadmin'}
    ]};
    let reads = 0;
    session.store.socket = {async groupFetchAllParticipating() {
        reads++;
        return {[group]:structuredClone(selected)};
    }};
    async function get(path) {
        switch (path) {
            case '/api/sessions/default': return {name:'default', status:'WORKING'};
            case '/api/sessions/default/me': return me;
            case '/api/default/groups': return groups.getGroups(session, {}, {});
            case '/api/default/groups/count': return groups.getGroupsCount(session);
            default: throw Error();
        }
    }
    const [row] = await senderDestinations.observe(get, key);
    const reference = 'test-sender-v1.' + row.binding;
    const target = async () => ({session:'default', chatId:await senderDestinations.resolve(get, key, reference)});
    const message = async () => controller.sendText(Object.assign(new MessageTextRequest(), await target(),
        {text, linkPreview:false}));
    const photo = async file => controller.sendImage(Object.assign(new MessageImageRequest(), await target(),
        {file, caption}));
    assert.deepEqual(await message(), {acceptedByStub:true});
    selected.participants[1].admin = null;
    await assert.rejects(photo(inline), /TEST destination unavailable/);
    assert.equal(calls.length, 1);
    selected.participants[1].admin = 'superadmin';
    assert.deepEqual(await photo(inline), {acceptedByStub:true});
    assert.equal(reads, 8);
    assert.equal(calls.length, 2);
    assert.equal(calls[0].text, text);
    assert.equal(calls[0].linkPreview, false);
    assert.deepEqual(calls[1].image, png);
    assert.equal(calls[1].caption, caption);
    assert.equal(calls[1].mimetype, inline.mimetype);
    assert.equal(calls[1].fileName, inline.filename);

    await assert.rejects(photo({}), error => error.getStatus?.() === 422);
    assert.equal(calls.length, 2);
    refuse = true;
    await assert.rejects(message(), error => error === failure);
    assert.equal(calls.length, 3);
    await assert.rejects(photo(inline), error => error === failure);
    assert.equal(calls.length, 4);
    assert.equal(fetches, 0);
}

check().then(() => {
    console.log('PASS — synthetic destination, administrator change, text, inline PNG, caption and refusals. No live session.');
    process.exit(0);
}, () => {
    console.error('FAIL — offline NOWEB payload check.');
    process.exit(1);
});
