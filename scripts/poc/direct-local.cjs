// IM-102/103. Test double for the private sender, never part of the AppHost export.
'use strict';
const assert = require('node:assert/strict');
const {randomBytes, timingSafeEqual} = require('node:crypto');
const {appendFile, readFile} = require('node:fs/promises');
const {createServer} = require('node:http');
const {networkInterfaces} = require('node:os');
const {attempt} = require('./direct-attempt.cjs');
const {observe} = require('./sender-destinations.cjs');
const {createConsent, readConsent} = require('./direct-consent.cjs');

async function main() {
    const [run, mode] = process.argv.slice(2);
    assert.ok(networkInterfaces().lo && Object.values(networkInterfaces()).flat().every(item => item.internal));
    assert.equal(process.versions.node.split('.')[0], '24');
    assert.match(process.env.INTELLIMAN_TRIAL_KEY || '', /^[0-9a-f]{64}$/);
    const secret = Buffer.from(process.env.INTELLIMAN_TRIAL_KEY);
    const key = Buffer.from(process.env.INTELLIMAN_TRIAL_KEY, 'hex');
    const vendor = require('node:module').createRequire('/app/package.json');
    const {ChattingController} = vendor('./dist/api/chatting.controller');
    const {GroupsController} = vendor('./dist/api/groups.controller');
    const {WhatsappSessionNoWebCore} = vendor('./dist/core/engines/noweb/session.noweb.core');
    const {NowebInMemoryStore} = vendor('./dist/core/engines/noweb/store/NowebInMemoryStore');
    const {MessageTextRequest} = vendor('./dist/structures/chatting.dto');
    const group = '0-0@g.us';
    const me = {id:'1@c.us'};
    const expected = 'Intelliman TEST · ' + run + '\nKia ora 🌿';
    const session = Object.create(WhatsappSessionNoWebCore.prototype);
    const groups = new GroupsController({});
    let calls = 0;
    let polls = 0;
    Object.assign(session, {
        store: new NowebInMemoryStore(),
        hooks: {
            activity:{promise:async () => {}},
            message:{sent:{call() {}}},
            wid:{chat:{promise:async id => id}}
        },
        sock: {async sendMessage(id, data) {
            calls++;
            // Count every invocation before any assertion or simulated result, including an attempted replay.
            await appendFile('/tmp/observed', '1');
            assert.equal(id, group);
            assert.equal(data.text, expected);
            assert.equal(data.linkPreview, false);
            assert.equal(calls, 1);
            return {key:{fromMe:true, remoteJid:id, id:'simulated'}};
        }}
    });
    session.store.socket = {async groupFetchAllParticipating() {
        return {[group]: {id:group, subject:'TEST', announce:false,
            participants:[{...me, admin:'admin'}, {id:'2@lid', admin:'superadmin'}]}};
    }};
    const controller = new ChattingController({async getWorkingSession(name) {
        assert.equal(name, 'default');
        return session;
    }});
    const read = async path => {
        switch (path) {
            case '/api/sessions/default': return {name:'default', status:'WORKING'};
            case '/api/sessions/default/me': return me;
            case '/api/default/groups': return groups.getGroups(session, {}, {});
            case '/api/default/groups/count': return groups.getGroupsCount(session);
            default: throw Error();
        }
    };
    // The discovery and synthetic approval process exits before the consumer reads its record.
    if (mode === 'approve') {
        const [entry] = await observe(read,key);
        const reference = 'test-sender-v1.' + entry.binding;
        const grant = randomBytes(32).toString('hex');
        const signal = AbortSignal.timeout(5000);
        const issue = createConsent({root:'/issued',run,key,owned:async()=>true,read});
        const {ticket} = await issue('preview',{grant,run,reference},signal);
        const result = await issue('authorize',{grant,run,ticket,text:expected},signal);
        assert.equal(result.stage,'authorized');
        assert.equal(calls,0);
        return process.exit(0);
    }
    const approval = await readConsent('/lab',run);
    const host = {run, key, approval, root:'/tmp', read,
        owned:async () => true,
        submit:payload => controller.sendText(Object.assign(new MessageTextRequest(), payload))};
    if (mode === 'replay') {
        assert.equal(await attempt(host, {jobId:run, text:expected}, AbortSignal.timeout(2000)), false);
        assert.equal(calls, 0);
        assert.equal(await readFile('/tmp/observed', 'utf8'), '1');
        console.log('PASS fresh sender process rejected the previous run without a second socket call');
        return process.exit(0);
    }

    createServer((req, res) => {
        const end = status => res.writeHead(status).end();
        async function handle() {
            const supplied = Buffer.from(req.headers['x-api-key'] || '');
            if (supplied.length !== secret.length || !timingSafeEqual(supplied, secret)) return end(403);
            if (req.method === 'GET' && req.url === '/api/sessions/default') {
                const status = ++polls <= 2 ? 'STARTING' : 'WORKING';
                return res.writeHead(200, {'Content-Type':'application/json'})
                    .end(JSON.stringify({name:'default', status}));
            }
            if (req.method !== 'POST' || req.url !== '/api/intelliman/direct' || polls < 3) return end(403);
            let buffer = '';
            for await (const chunk of req.setEncoding('utf8')) {
                if ((buffer += chunk).length > 512) return end(400);
            }
            const accepted = await attempt(host, JSON.parse(buffer), AbortSignal.timeout(20000));
            if (!accepted || calls !== 1) return end(409);
            res.setHeader('X-Intelliman-Trial', run);
            end(204);
        }
        handle().catch(() => end(503));
    }).listen(3000, '127.0.0.1');
}

main().catch(() => {
    console.error('Isolated Direct sender check failed.');
    process.exit(1);
});
