// IM-102 #8. Run as stdin in the isolated pinned WAHA image. Do not construct a live session.
'use strict';
const assert = require('node:assert/strict');
const {networkInterfaces} = require('node:os');
assert.ok(Object.values(networkInterfaces()).flat().every(item => item.internal));
const {ChattingController} = require('./dist/api/chatting.controller');
const {WhatsappSessionNoWebCore} = require('./dist/core/engines/noweb/session.noweb.core');
const {NowebInMemoryStore} = require('./dist/core/engines/noweb/store/NowebInMemoryStore');
const {MessageTextRequest, MessageImageRequest} = require('./dist/structures/chatting.dto');

const group = '0-0@g.us';
const target = {session:'default', chatId:group};
const text = '  Intelliman TEST\nKia ora • pōhutukawa 🌿\n第二行  ';
const caption = 'TEST 📷\nTāmaki Makaurau';
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC', 'base64');
const inline = {mimetype:'image/png', filename:'test.png', data:png.toString('base64')};
const message = () => Object.assign(new MessageTextRequest(), target, {text, linkPreview:false});
const photo = file => Object.assign(new MessageImageRequest(), target, {file, caption});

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
    assert.deepEqual(await controller.sendText(message()), {acceptedByStub:true});
    assert.deepEqual(await controller.sendImage(photo(inline)), {acceptedByStub:true});
    assert.equal(calls.length, 2);
    assert.equal(calls[0].text, text);
    assert.equal(calls[0].linkPreview, false);
    assert.deepEqual(calls[1].image, png);
    assert.equal(calls[1].caption, caption);
    assert.equal(calls[1].mimetype, inline.mimetype);
    assert.equal(calls[1].fileName, inline.filename);

    await assert.rejects(controller.sendImage(photo({})), error => error.getStatus?.() === 422);
    assert.equal(calls.length, 2);
    refuse = true;
    await assert.rejects(controller.sendText(message()), error => error === failure);
    assert.equal(calls.length, 3);
    await assert.rejects(controller.sendImage(photo(inline)), error => error === failure);
    assert.equal(calls.length, 4);
    assert.equal(fetches, 0);
}

check().then(() => {
    console.log('PASS — synthetic text, inline PNG, caption, missing source and socket refusals. No live session.');
    process.exit(0);
}, () => {
    console.error('FAIL — offline NOWEB payload check.');
    process.exit(1);
});
