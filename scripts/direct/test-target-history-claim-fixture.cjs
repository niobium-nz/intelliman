'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {exactClaimReader}=require('./target-history-claim-fixture.cjs');
const {normalizeIdentity}=require('./catalog-worker.cjs');
const fingerprint=normalizeIdentity({id:'12345@c.us'}),slot='im-'+'a'.repeat(32),group='12345@g.us';
const query='/api/default/chats/'+encodeURIComponent(group)+'/messages?limit=3&offset=0&filter.timestamp.gte=100&filter.timestamp.lte=200&filter.fromMe=true&sortBy=timestamp&sortOrder=desc&merge=false&downloadMedia=false';
function fixture(opts={}) {
    const calls=[];const claim={claim:'fixture',etag:'one',slot,fingerprint,group,binding:'b'.repeat(64),from:100,through:200,limit:3,deadline:400};
    let reads=0;
    const guard=exactClaimReader({slot,fingerprint,clock:()=>300,verifyMount:async()=>opts.mount!==false,
        readClaim:async()=>opts.none?null:{...claim,etag:opts.stale&&++reads===3?'two':'one'},
        vendor:async(path,method,body)=>{
            assert.equal(method,'GET');assert.equal(body,undefined);calls.push(path);
            if(path==='/api/server/version')return Response.json({version:'2026.11.1',engine:'NOWEB'});
            if(path==='/api/sessions/'+slot)return Response.json({name:slot,status:'WORKING',config:{noweb:{store:{enabled:false}},webhooks:[]}});
            if(path.endsWith('/me'))return Response.json({id:opts.wrong?'86754@c.us':'12345@c.us'});
            assert.equal(path,query.replace('/default/','/'+slot+'/'));
            return Response.json([{id:'true_12345@g.us_FICTION',from:group,fromMe:true,timestamp:150,body:'private fiction',_data:{key:{id:'FICTION',remoteJid:group,fromMe:true},message:'private fiction'}},
                {id:'wrong',from:'987@g.us',fromMe:true,timestamp:150,_data:{key:{remoteJid:'987@g.us',id:'WRONG',fromMe:true}}}]);
        }});
    return {guard,calls};
}
test('one claimed exact read-only group query strips body and unrelated rows',async()=>{
    const {guard,calls}=fixture();
    const result=await (await guard(query,'GET')).json();
    assert.equal(result.length,1);assert.equal(result[0]._data.key.id,'FICTION');
    assert.ok(!JSON.stringify(result).includes('private fiction'));assert.equal(calls.length,7);
    await assert.rejects(guard(query,'GET'));assert.equal(calls.length,7);
});
test('deny widened parameters, routes, methods, missing claim/mount before vendor',async()=>{
    for(const path of [query+'&limit=50',query.replace('offset=0','offset=1'),query.replace('fromMe=true','fromMe=false'),query.replace('downloadMedia=false','downloadMedia=true'),query.replace('lte=200','lte=201'),'/api/sendText','/api/default/groups','/api/sessions/default/me']){
        const f=fixture();await assert.rejects(f.guard(path,'GET'));assert.equal(f.calls.length,0);
    }
    for(const options of [{none:true},{mount:false}]){
        const f=fixture(options);await assert.rejects(f.guard(query,'GET'));assert.equal(f.calls.length,0);
    }
    const f=fixture();await assert.rejects(f.guard(query,'POST'));assert.equal(f.calls.length,0);
});
test('wrong linked account or changed durable claim cannot expose rows',async()=>{
    const a=fixture({wrong:true});await assert.rejects(a.guard(query,'GET'));assert.equal(a.calls.length,3);
    const b=fixture({stale:true});await assert.rejects(b.guard(query,'GET'));assert.equal(b.calls.length,7);
});
