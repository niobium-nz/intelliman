// One TEST-only read of the exact named provider session after an ambiguous
// pause. No lifecycle calls. Return only the fixed state and elapsed time.
'use strict';
const assert = require('node:assert/strict');
const {performance}=require('node:perf_hooks');
const states=new Set(['WORKING','STARTING','STOPPED','FAILED','SCAN_QR_CODE']);
const MAX=4*1024*1024;

async function readJson(response) {
    if (!response.ok || !response.headers.get('content-type')?.toLowerCase().startsWith('application/json'))
        throw Error('unavailable');
    const reader=response.body.getReader(), chunks=[];
    let size=0;
    try {
        while (true) {
            const {done,value}=await reader.read();
            if (done) break;
            size+=value.length;
            if (size>MAX) throw Error('unavailable');
            chunks.push(Buffer.from(value));
        }
        return JSON.parse(Buffer.concat(chunks).toString('utf8'));
    } finally { await reader.cancel().catch(()=>{}); }
}

async function readback(slot, key, get=fetch, now=()=>performance.now()) {
    assert.match(slot,/^im-[a-f0-9]{32}$/);
    assert.ok(typeof key==='string' && key.length>=32);
    const start=now();
    try {
        const options={headers:{'X-Api-Key':key},redirect:'error',signal:AbortSignal.timeout(110000)};
        const root='http://127.0.0.1:3108/';
        const version=await readJson(await get(root+'api/version',options));
        if (version.version!=='2026.11.1' || version.engine!=='NOWEB') throw Error('unavailable');
        const session=await readJson(await get(root+'api/sessions/'+slot,options));
        if (session.name!==slot || !states.has(session.status)
            || session.config?.noweb?.store?.enabled!==false
            || (session.config?.webhooks!=null && (!Array.isArray(session.config.webhooks) || session.config.webhooks.length!==0)))
            throw Error('unavailable');
        return {state:session.status,elapsedMs:Math.round(now()-start)};
    } catch { return {state:'Unavailable',elapsedMs:Math.round(now()-start)}; }
}
module.exports={readback};
