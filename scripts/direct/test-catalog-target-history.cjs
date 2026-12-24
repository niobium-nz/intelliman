'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const {EventEmitter}=require('node:events');
const {catalogTargetHistory}=require('./catalog-target-history.cjs');
const {normalizeIdentity}=require('./catalog-worker.cjs');
const fingerprint=normalizeIdentity({id:'1234@c.us'}),slot='im-'+'a'.repeat(32),group='12345@g.us',secret='b'.repeat(64);
const expected=createHash('sha256').update(JSON.stringify(['NOWEB-v1',group,'fictional_receipt'])).digest('hex');
assert.equal(expected,'f3724abf4cca21063db0227d4fddb26ff63944774d5893d7e39802fe49dbc08e');
const path='/api/intelliman/retained-target-history?group='+encodeURIComponent(group)+'&fingerprint='+fingerprint+'&expected='+expected+'&from=100&through=200&limit=3';
function setup(options={}) {
    const calls=[];let proofs=0,accounts=0,fallbacks=0;
    const row={id:'true_'+group+'_fictional_receipt_1234@c.us',from:group,fromMe:true,timestamp:150,
        body:'Fictional private body',_data:{key:{id:'fictional_receipt',remoteJid:group,fromMe:true,participant:'1234@s.whatsapp.net'}}};
    const api=catalogTargetHistory({enabled:options.enabled!==false,secret,slot,fingerprint,now:()=>300,
        ready:()=>options.ready!==false,verify:async()=>{if(options.lostMount&&++proofs>=3)throw Error('fixture lost mount');},
        vendor:async(request,method,data)=>{
            calls.push(request);assert.equal(method,'GET');assert.equal(data,undefined);
            if(request==='/api/server/version')return Response.json({version:'2026.11.1',engine:'NOWEB'});
            if(request==='/api/sessions/'+slot)return Response.json({name:slot,status:options.stopped?'STOPPED':'WORKING',config:{noweb:{store:{enabled:false}},webhooks:[]}});
            if(request==='/api/sessions/'+slot+'/me')return Response.json({id:options.changed&&++accounts>=2?'5678@c.us':'1234@s.whatsapp.net'});
            assert.equal(request,'/api/'+slot+'/chats/'+encodeURIComponent(group)+'/messages?limit=3&offset=0&filter.timestamp.gte=100&filter.timestamp.lte=199&filter.fromMe=true&sortBy=timestamp&sortOrder=desc&merge=false&downloadMedia=false');
            if(options.oversized)return Response.json([{...row,body:'a'.repeat(300000)}]);
            if(options.duplicates)return Response.json([row,row]);
            return Response.json([options.wrong?{...row,id:'true_'+group+'_other',_data:{key:{...row._data.key,id:'other'}}}:row,
                {...row,from:'900@g.us'}, {...row,timestamp:200}]);
        }});
    const invoke=async(url=path,method='GET',key=secret,headers={})=>{
        const req={url,method,headers:{'x-api-key':key,...headers}};
        const res=new EventEmitter();
        res.writeHead=(code,h)=>{res.code=code;res.headers=h;return res;};
        res.end=body=>{res.body=body;};
        await api(req,res,async()=>{fallbacks++;res.writeHead(418,{}).end();});
        return res;
    };
    return {invoke,calls,get fallbacks(){return fallbacks;}};
}
test('exact proof only, actual named Working account and mount before/after, no body or raw ID',async()=>{
    const f=setup();const r=await f.invoke();assert.equal(r.code,200);
    assert.deepEqual(JSON.parse(r.body),{inspectedEntries:3,exactIdentityFound:true});
    assert.equal(r.headers['X-Intelliman-Guard'],'history-proof-v1');assert.equal(r.headers['X-Intelliman-Catalog-Account'],fingerprint);
    assert.equal(f.calls.length,7);assert.equal(f.fallbacks,0);assert.ok(!r.body.includes('fictional_receipt'));
});
test('disabled/idle/wrong credential or malformed query never calls vendor or fallback',async()=>{
    for(const opts of [{enabled:false},{ready:false}]){const f=setup(opts);assert.notEqual((await f.invoke()).code,200);assert.equal(f.calls.length,0);}
    for(const [url,method,key,headers] of [
        [path,'POST',secret,{}],[path,'GET','c'.repeat(64),{}],[path,'GET',secret,{'content-length':'1'}],
        [path+'&offset=1','GET',secret,{}],[path+'&limit=3','GET',secret,{}],[path.replace('limit=3','limit=51'),'GET',secret,{}],
        [path.replace('through=200','through=400'),'GET',secret,{}],[path.replace(fingerprint,'c'.repeat(64)),'GET',secret,{}],
        [path.replace(encodeURIComponent(group),'not-a-group'),'GET',secret,{}]
    ]){const f=setup();assert.notEqual((await f.invoke(url,method,key,headers)).code,200);assert.equal(f.calls.length,0);assert.equal(f.fallbacks,0);}
    const f=setup();assert.equal((await f.invoke('/api/sendText','POST')).code,418);assert.equal(f.fallbacks,1);
});
test('wrong, duplicate, changed account, unavailable mount and oversized response cannot prove acceptance',async()=>{
    for(const options of [{wrong:true},{duplicates:true}]){const f=setup(options);const r=await f.invoke();assert.equal(r.code,200);assert.equal(JSON.parse(r.body).exactIdentityFound,false);}
    for(const options of [{changed:true},{lostMount:true},{stopped:true},{oversized:true}]){
        const f=setup(options);const r=await f.invoke();assert.equal(r.code,503);assert.equal(r.body,undefined);
        if(options.stopped)assert.equal(f.calls.length,2);
    }
});
