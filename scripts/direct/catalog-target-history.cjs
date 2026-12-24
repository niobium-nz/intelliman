// Named-worker-only exact retained receipt proof. The existing guard key
// authenticates the role-local C# Dispatcher, which owns the frozen target,
// configured route, durable CAS reservation and ETag checks. This endpoint
// never returns provider rows or starts a session.
'use strict';
const assert=require('node:assert/strict');
const {createHash,timingSafeEqual}=require('node:crypto');
const {normalizeIdentity,slotPattern,fingerprintPattern}=require('./catalog-worker.cjs');
const path='/api/intelliman/retained-target-history';
const groupPattern=/^[0-9]{1,32}(-[0-9]{1,32})?@g\.us$/;
const participantPattern=/^[0-9]{1,32}@(c\.us|s\.whatsapp\.net|lid)$/;
const normalize=value=>value.replace(/@s\.whatsapp\.net$/,'@c.us');
const receipt=(group,id)=>createHash('sha256').update(JSON.stringify(['NOWEB-v1',group,id]),'utf8').digest('hex');

function checkedQuery(url,fingerprint,now) {
    assert.ok(typeof url==='string'&&url.length<=768);
    const u=new URL(url,'http://127.0.0.1');
    assert.equal(u.pathname,path);assert.equal(u.hash,'');
    const pairs=[...u.searchParams];
    assert.deepEqual(pairs.map(([k])=>k),['group','fingerprint','expected','from','through','limit']);
    const {group,fingerprint:requested,expected,from,through,limit}=Object.fromEntries(pairs);
    assert.match(group,groupPattern);assert.equal(requested,fingerprint);assert.match(expected,fingerprintPattern);
    for(const field of [from,through,limit])assert.match(field,/^(0|[1-9][0-9]{0,11})$/);
    const lo=Number(from),hi=Number(through),size=Number(limit);
    assert.ok(lo>0&&hi>lo&&hi-lo<=86400&&hi<=Math.ceil(now)&&size>=1&&size<=50);
    // Only the canonical encoded query emitted by the trusted C# client.
    assert.equal(url,path+'?group='+encodeURIComponent(group)+'&fingerprint='+fingerprint+'&expected='+expected+'&from='+lo+'&through='+hi+'&limit='+size);
    return {group,expected,lo,hi,size};
}

async function boundedJson(response,signal) {
    assert.equal(response.status,200);
    assert.equal(response.headers.get('content-type')?.split(';')[0],'application/json');
    const reader=response.body.getReader();
    const packets=[];let bytes=0;
    try {
        while(true) {
            signal.throwIfAborted();
            const item=await reader.read();if(item.done)break;
            bytes+=item.value.byteLength;assert.ok(bytes<=256*1024);
            packets.push(item.value);
        }
        return JSON.parse(Buffer.concat(packets,bytes).toString('utf8'));
    } finally {await reader.cancel().catch(()=>{});}
}

function exactMatch(row,group,lo,hi,expected) {
    const key=row?._data?.key;
    if(row?.from!==group||row.fromMe!==true||key?.remoteJid!==group||key.fromMe!==true
        ||typeof key.id!=='string'||!/^[a-zA-Z0-9_-]{1,180}$/.test(key.id)
        ||!Number.isSafeInteger(row.timestamp)||row.timestamp<lo||row.timestamp>=hi
        ||row.isGroupStatus===true||key.isViewOnce===true)return false;
    const p=key.participant;
    if(p!=null&&(typeof p!=='string'||!participantPattern.test(p)))return false;
    if(row.id!=='true_'+group+'_'+key.id+(p==null?'':'_'+normalize(p)))return false;
    return receipt(group,key.id)===expected;
}

function catalogTargetHistory({enabled,secret,ready,verify,vendor,slot,fingerprint,now=()=>Date.now()/1000}) {
    assert.match(secret,/^[a-f0-9]{64}$/);assert.match(slot,slotPattern);assert.match(fingerprint,fingerprintPattern);
    let busy=false;
    return async (req,res,fallback)=>{
        if(typeof req.url!=='string'||!req.url.startsWith(path))return fallback(req,res);
        const fail=code=>res.writeHead(code,{'Cache-Control':'no-store'}).end();
        const supplied=Buffer.from(req.headers['x-api-key']||'');
        if(!enabled||supplied.length!==64||!timingSafeEqual(supplied,Buffer.from(secret))||
            req.method!=='GET'||req.headers['transfer-encoding']||!['0',undefined].includes(req.headers['content-length']))return fail(403);
        let input;
        try{input=checkedQuery(req.url,fingerprint,now());}catch{return fail(400);}
        if(!ready()||busy)return fail(503);
        busy=true;
        const abandoned=new AbortController();res.on('close',()=>abandoned.abort());
        const signal=AbortSignal.any([abandoned.signal,AbortSignal.timeout(8000)]);
        const owned=async()=>{await verify();signal.throwIfAborted();assert.ok(ready());};
        const json=async p=>boundedJson(await vendor(p,'GET',undefined,signal),signal);
        async function account() {
            const version=await json('/api/server/version');
            assert.equal(version.version,'2026.11.1');assert.equal(version.engine,'NOWEB');
            const selected=await json('/api/sessions/'+slot);
            assert.equal(selected.name,slot);assert.equal(selected.status,'WORKING');
            assert.equal(selected.config?.noweb?.store?.enabled,false);
            assert.ok(selected.config.webhooks==null||Array.isArray(selected.config.webhooks)&&selected.config.webhooks.length===0);
            assert.equal(normalizeIdentity(await json('/api/sessions/'+slot+'/me')),fingerprint);
            await owned();
        }
        try {
            await owned();await account();
            const {group,expected,lo,hi,size}=input;
            const request='/api/'+slot+'/chats/'+encodeURIComponent(group)+'/messages?limit='+size
                +'&offset=0&filter.timestamp.gte='+lo+'&filter.timestamp.lte='+(hi-1)
                +'&filter.fromMe=true&sortBy=timestamp&sortOrder=desc&merge=false&downloadMedia=false';
            const rows=await json(request);
            assert.ok(Array.isArray(rows)&&rows.length<=size);
            await account();
            const exact=rows.filter(row=>exactMatch(row,group,lo,hi,expected)).length===1;
            res.writeHead(200,{'Cache-Control':'no-store','Content-Type':'application/json',
                'X-Intelliman-Guard':'history-proof-v1','X-Intelliman-Catalog-Account':fingerprint});
            res.end(JSON.stringify({inspectedEntries:rows.length,exactIdentityFound:exact}));
        } catch {return fail(503);} finally {busy=false;}
    };
}
module.exports={catalogTargetHistory,checkedQuery,exactMatch};
