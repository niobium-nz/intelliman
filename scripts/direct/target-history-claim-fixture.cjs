// Source-only contract candidate. No listener or registration in either guard.
// readClaim MUST come from trusted durable claim custody, not request parameters.
'use strict';
const assert = require('node:assert/strict');
const {normalizeIdentity, slotPattern, fingerprintPattern}=require('./catalog-worker.cjs');
function exactClaimReader({readClaim, verifyMount, vendor, clock, slot, fingerprint}) {
    assert.match(slot,slotPattern); assert.match(fingerprint,fingerprintPattern);
    let consumed=false, busy=false;
    const fields=['claim','etag','slot','fingerprint','group','binding','from','through','limit','deadline'];
    async function scope(signal) {
        const c=await readClaim(signal);
        assert.ok(c && typeof c.claim==='string' && c.claim.length>0 && typeof c.etag==='string' && c.etag!=='' && c.etag!=='*');
        assert.equal(c.slot,slot);assert.equal(c.fingerprint,fingerprint);assert.match(c.group,/^[0-9-]{1,64}@g\.us$/);
        assert.match(c.binding,fingerprintPattern);
        assert.ok(Number.isSafeInteger(c.from)&&c.from>=0&&Number.isSafeInteger(c.through)&&c.through>c.from&&c.through-c.from<=86400);
        assert.ok(Number.isSafeInteger(c.limit)&&c.limit>=1&&c.limit<=50);
        assert.ok(Number.isSafeInteger(c.deadline)&&clock()<c.deadline&&c.through<=clock());
        assert.equal(await verifyMount(slot,signal),true);
        return Object.freeze(Object.fromEntries(fields.map(key=>[key,c[key]])));
    }
    const get=(path,signal)=>vendor(path,'GET',undefined,signal).then(r=>r.json());
    async function account(signal) {
        const version=await get('/api/server/version',signal);
        assert.equal(version.version,'2026.11.1');assert.equal(version.engine,'NOWEB');
        const s=await get('/api/sessions/'+slot,signal);
        assert.equal(s.name,slot);assert.equal(s.status,'WORKING');
        assert.equal(s.config?.noweb?.store?.enabled,false);
        assert.ok(s.config.webhooks==null||Array.isArray(s.config.webhooks)&&s.config.webhooks.length===0);
        assert.equal(normalizeIdentity(await get('/api/sessions/'+slot+'/me',signal)),fingerprint);
    }
    return async (path,method,body,signal)=>{
        assert.equal(method,'GET');assert.equal(body,undefined);assert.ok(!consumed&&!busy);
        busy=true;
        try {
            const c=await scope(signal);
            const suffix='/chats/'+encodeURIComponent(c.group)+'/messages?limit='+c.limit+'&offset=0&filter.timestamp.gte='+c.from+'&filter.timestamp.lte='+c.through+'&filter.fromMe=true&sortBy=timestamp&sortOrder=desc&merge=false&downloadMedia=false';
            assert.equal(path,'/api/default'+suffix);
            consumed=true;
            await account(signal);
            assert.deepEqual(await scope(signal),c);
            const rows=await get('/api/'+slot+suffix,signal);
            assert.ok(Array.isArray(rows)&&rows.length<=c.limit);
            await account(signal);
            assert.deepEqual(await scope(signal),c);
            // Return only the exact scoped outbound identity fields. No body, attachment or contact data.
            const safe=rows.filter(r=>r?.from===c.group&&r?.fromMe===true&&r?._data?.key?.remoteJid===c.group&&r?._data?.key?.fromMe===true
                &&r._data.key.participant==null&&typeof r.id==='string'&&r.id.length<=256&&typeof r._data.key.id==='string'&&r._data.key.id.length<=180
                &&Number.isSafeInteger(r.timestamp)&&r.timestamp>=c.from&&r.timestamp<=c.through)
                .map(r=>({id:r.id,from:c.group,fromMe:true,timestamp:r.timestamp,isGroupStatus:r.isGroupStatus===true,
                    _data:{key:{id:r._data.key.id,remoteJid:c.group,fromMe:true}}}));
            return Response.json(safe);
        } finally {busy=false;}
    };
}
module.exports={exactClaimReader};
