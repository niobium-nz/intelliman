// Synthetic only. No terminal interaction, real address, login, or GitHub write.
'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {fixture} = require('./rehearse-selection.cjs');
const {sender} = require('./selection.cjs');
const {transfer, store} = require('./selection-operator.cjs');

test('private operator shows only the preview and envelopes and sends the map to the fixed TEST sink', async () => {
    const sample=await fixture();
    const service=sender(sample.host);
    const {signal}=new AbortController();
    const shown=[];
    const saved=[];
    let count=0;
    await transfer({file:sample.file,
        show:(label,value) => shown.push([label,value]),
        ask:async () => {
            if (++count===1) return JSON.stringify(await service.preview(sample.grant,shown[0][1],signal));
            if (count===2) return 'CONFIRM ORIGINAL TEST GROUP';
            return JSON.stringify({sealedValue:await service.release(sample.grant,shown[2][1],signal)});
        },
        save:value => {saved.push(JSON.parse(value)); return true;}
    });
    assert.equal(JSON.stringify(shown).includes(sample.group.id),false);
    assert.deepEqual(saved,[{'original-test':sample.group.id}]);
});

test('a declined phone confirmation cannot reach the sink', async () => {
    const sample=await fixture();
    const service=sender(sample.host);
    const {signal}=new AbortController();
    let request;
    let count=0;
    await assert.rejects(transfer({file:sample.file,show:(_,value) => {request ??= value;},
        ask:async () => ++count===1 ? JSON.stringify(await service.preview(sample.grant,request,signal)) : 'not confirmed',
        save:() => {throw Error('must not store');}
    }), /TEST selection unavailable/);
    assert.equal(count,2);
});

test('the only CLI sink is the GitHub TEST environment and plaintext is provided on stdin', () => {
    const payload='{"original-test":"1-1@g.us"}';
    assert.equal(store(payload,(command,args,options) => {
        assert.equal(command,'gh');
        assert.deepEqual(args,['secret','set','DIRECT_DESTINATION_GROUPS','--repo','niobium-nz/intelliman','--env','test']);
        assert.equal(options.input,payload);
        assert.equal(args.includes(payload),false);
        assert.equal(options.env.GH_DEBUG,undefined);
        return {status:0};
    }),true);
    assert.equal(store(payload,() => ({status:1})),false);
});
