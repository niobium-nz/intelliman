// Dedicated named invitation-only supervisor. No ordinary sender route is
// exposed in this mode. The existing same-app guard key authenticates C#
// custody/consent authority; raw provider key never leaves this process.
'use strict';
const assert=require('node:assert/strict');
const {createHash,randomBytes,timingSafeEqual}=require('node:crypto');
const {normalizeIdentity,slotPattern,fingerprintPattern}=require('./catalog-worker.cjs');
const groupPattern=/^[0-9]{1,32}(-[0-9]{1,32})?@g\.us$/;
const addressPattern=/^[0-9]{1,32}@(c\.us|s\.whatsapp\.net|lid)$/;
const numberPattern=/^\+[1-9][0-9]{6,14}$/;
const codePattern=/^[A-Za-z0-9_-]{10,64}$/;
const prefix='You are invited to join this WhatsApp group if you wish: https://chat.whatsapp.com/';
const url='https://chat.whatsapp.com/';
const hash=value=>createHash('sha256').update(value,'utf8').digest('hex');
const normalize=value=>value.replace(/@s\.whatsapp\.net$/,'@c.us');
const phone=value=>typeof value==='string'&&addressPattern.test(value)&&normalize(value).endsWith('@c.us');
const shape=(obj,keys)=>obj&&Object.getPrototypeOf(obj)===Object.prototype&&Object.keys(obj).sort().join(',')===keys;
const exact=(a,b)=>typeof a==='string'&&Buffer.byteLength(a)===Buffer.byteLength(b)&&timingSafeEqual(Buffer.from(a),Buffer.from(b));
const observation=(eligibility,owningIdentityVerified=false,linkVerified=false)=>({eligibility,owningIdentityVerified,linkVerified});
const result=(outcome,receiptDigest=null)=>({outcome,receiptDigest});
const base='/api/intelliman/invitation/';
const TTL=10000;

async function readBytes(response,limit,signal) {
    assert.equal(response.status,200);
    const reader=response.body.getReader(),parts=[];let size=0;
    try {
        for(;;){signal.throwIfAborted();const next=await reader.read();if(next.done)break;
            size+=next.value.length;assert.ok(size<=limit);parts.push(Buffer.from(next.value));}
        return Buffer.concat(parts,size);
    } finally {await reader.cancel().catch(()=>{});}
}
function membership(rows,owner,recipient) {
    if(!Array.isArray(rows)||rows.length<1||rows.length>1024)return 'UncertainContact';
    const ids=new Set(),phones=new Set();let ownerCount=0,admin=false,member=false,unknown=false;
    for(const p of rows) {
        if(typeof p?.id!=='string'||!addressPattern.test(p.id)||!['participant','admin','superadmin'].includes(p.role)
            ||p.pn!=null&&!phone(p.pn))return 'UncertainContact';
        const id=normalize(p.id);let pn=p.pn!=null?normalize(p.pn):phone(id)?id:null;
        if(pn==null&&id===owner.lid&&phone(owner.id))pn=owner.id;
        if(phone(id)&&pn!==id||ids.has(id)||pn!=null&&phones.has(pn))return 'UncertainContact';
        ids.add(id);if(pn!=null)phones.add(pn);else unknown=true;
        if(id===owner.id||id===owner.lid||pn===owner.id) {
            ownerCount++;admin=['admin','superadmin'].includes(p.role);
            if(id===owner.lid&&phone(owner.id)&&pn!=null&&pn!==owner.id)return 'PermissionDenied';
        }
        if(pn===recipient||id===recipient)member=true;
    }
    if(ownerCount!==1||!admin)return 'PermissionDenied';
    if(member)return 'AlreadyMember';
    return unknown?'UncertainContact':'Eligible';
}
function checkedBindings(bindings) {
    assert.ok(Array.isArray(bindings)&&bindings.length>=1&&bindings.length<=100);
    const map=new Map();
    for(const row of bindings) {
        assert.ok(shape(row,'existingLinkDigest,group')
            &&typeof row.group==='string'&&row.group===row.group.trim()&&groupPattern.test(row.group)
            &&typeof row.existingLinkDigest==='string'&&row.existingLinkDigest===row.existingLinkDigest.trim()
            &&fingerprintPattern.test(row.existingLinkDigest));
        assert.ok(!map.has(row.group));map.set(row.group,row.existingLinkDigest);
    }
    return map;
}

function catalogInvitation({secret,slot,fingerprint,bindings,ready,verify,vendor,start,now=()=>performance.now()}) {
    assert.match(secret,/^[a-f0-9]{64}$/);assert.match(slot,slotPattern);assert.match(fingerprint,fingerprintPattern);
    const allowed=checkedBindings(bindings);let prepared=null,busy=false;
    const json=async(path,signal)=>{
        const res=await vendor(path,'GET',undefined,signal);
        assert.equal(res.headers.get('content-type')?.split(';')[0],'application/json');
        return JSON.parse((await readBytes(res,256*1024,signal)).toString('utf8'));
    };
    async function owned(signal) {await verify();signal.throwIfAborted();assert.ok(ready());}
    async function account(signal) {
        await owned(signal);
        const version=await json('/api/server/version',signal);
        assert.equal(version.version,'2026.11.1');assert.equal(version.engine,'NOWEB');
        const s=await json('/api/sessions/'+slot,signal);
        assert.equal(s.name,slot);assert.equal(s.status,'WORKING');
        assert.equal(s.config?.noweb?.store?.enabled,false);
        assert.ok(s.config.webhooks==null||Array.isArray(s.config.webhooks)&&s.config.webhooks.length===0);
        const me=await json('/api/sessions/'+slot+'/me',signal);
        assert.equal(normalizeIdentity(me),fingerprint);
        return {id:normalize(me.id),lid:me.lid??null};
    }
    async function link(group,signal) {
        const response=await vendor('/api/'+slot+'/groups/'+encodeURIComponent(group)+'/invite-code','GET',undefined,signal);
        const type=response.headers.get('content-type')?.split(';')[0];
        let code=(await readBytes(response,1024,signal)).toString('utf8');
        if(type==='application/json')code=JSON.parse(code);else assert.ok(['text/html','text/plain'].includes(type));
        assert.ok(typeof code==='string'&&codePattern.test(code));
        return code;
    }
    function scope(body) {
        assert.ok(shape(body,'accountFingerprint,existingLinkDigest,group,mobileNumber'));
        assert.equal(body.accountFingerprint,fingerprint);
        assert.ok(typeof body.group==='string'&&allowed.get(body.group)===body.existingLinkDigest);
        assert.ok(typeof body.mobileNumber==='string'&&numberPattern.test(body.mobileNumber));
        return {...body};
    }
    async function inspect(s,signal) {
        const owner=await account(signal),recipient=s.mobileNumber.slice(1)+'@c.us';
        const rows=await json('/api/'+slot+'/groups/'+encodeURIComponent(s.group)+'/participants/v2',signal);
        const member=membership(rows,owner,recipient);
        if(['PermissionDenied','UncertainContact'].includes(member))return {proof:observation(member,true,false)};
        const code=await link(s.group,signal);
        if(hash(url+code)!==s.existingLinkDigest)return {proof:observation('PermissionDenied',true,false)};
        const contact=await json('/api/contacts/check-exists?phone='+s.mobileNumber.slice(1)+'&session='+slot,signal);
        let kind;
        if(contact.numberExists===false&&contact.chatId==null)kind='InvalidContact';
        else if(contact.numberExists!==true||!phone(contact.chatId)||normalize(contact.chatId)!==recipient
            ||contact.pn!=null&&(!phone(contact.pn)||normalize(contact.pn)!==recipient))kind='UncertainContact';
        else kind=member;
        assert.deepEqual(await account(signal),owner);await owned(signal);
        return kind==='Eligible'?{proof:observation(kind,true,true),code,recipient,owner}:{proof:observation(kind,true,true)};
    }
    return async (req,res)=>{
        const fail=status=>res.writeHead(status,{'Cache-Control':'no-store'}).end();
        const respond=data=>{res.writeHead(200,{'Cache-Control':'no-store','Content-Type':'application/json',
            'X-Intelliman-Guard':'invitation-v1','X-Intelliman-Catalog-Account':fingerprint});res.end(JSON.stringify(data));};
        if(!exact(req.headers['x-api-key'],secret)||req.method!=='POST'||!['observe','prepare','commit'].some(op=>req.url===base+op))return fail(403);
        if(!/^application\/json(;|$)/i.test(req.headers['content-type']||''))return fail(400);
        let raw='';for await(const chunk of req.setEncoding('utf8')){raw+=chunk;if(Buffer.byteLength(raw)>1024)return fail(413);}
        let body;try{body=JSON.parse(raw);}catch{return fail(400);}
        const op=req.url.slice(base.length);
        let s;
        if(op==='commit'){
            if(!shape(body,'ticket')||typeof body.ticket!=='string'||!fingerprintPattern.test(body.ticket))return fail(400);
        }else {try{s=scope(body);}catch{return fail(403);}}
        // Only a valid exact invitation scope may lazily start the explicitly
        // enabled dedicated runtime. Malformed/no-credential/commit never start.
        if(op!=='commit'&&!ready())start();
        if(!ready()||busy)return fail(503);
        busy=true;
        const controller=new AbortController();res.on('close',()=>controller.abort());
        const signal=AbortSignal.any([controller.signal,AbortSignal.timeout(8000)]);
        let submitted=false;
        try {
            if(prepared&&now()>=prepared.expires)prepared=null;
            if(op==='commit'){
                if(!prepared||!exact(body.ticket,prepared.ticket))return respond(result('RefusedBeforeSubmit'));
                const claim=prepared;prepared=null; // consume before any possible provider operation
                if(now()>=claim.expires)return respond(result('RefusedBeforeSubmit'));
                assert.deepEqual(await account(signal),claim.owner);
                // The prepared snapshot is bounded, but a new member or revoked
                // administrator between prepare and commit must not submit.
                const currentMembers=await json('/api/'+slot+'/groups/'+encodeURIComponent(claim.scope.group)+'/participants/v2',signal);
                if(membership(currentMembers,claim.owner,claim.recipient)!=='Eligible')return respond(result('RefusedBeforeSubmit'));
                const code=await link(claim.scope.group,signal);
                if(code!==claim.code||hash(url+code)!==claim.scope.existingLinkDigest)return respond(result('RefusedBeforeSubmit'));
                assert.deepEqual(await account(signal),claim.owner);
                await owned(signal);
                if(now()>=claim.expires)return respond(result('RefusedBeforeSubmit'));
                signal.throwIfAborted();
                submitted=true;
                const r=await vendor('/api/sendText','POST',{session:slot,chatId:claim.recipient,text:prefix+claim.code,linkPreview:false},signal);
                if((r.status!==200&&r.status!==201)||r.headers.get('content-type')?.split(';')[0]!=='application/json')return respond(result('Unknown'));
                // Normalize Created response without forwarding its body.
                const proof=JSON.parse((await readBytes(new Response(r.body,{status:200,headers:r.headers}),256*1024,signal)).toString('utf8'));
                const key=proof?.key;
                if(typeof key?.id!=='string'||!/^[A-Za-z0-9_-]{1,180}$/.test(key.id)||key.fromMe!==true||!phone(key.remoteJid)||normalize(key.remoteJid)!==claim.recipient)
                    return respond(result('Unknown'));
                return respond(result('Accepted',hash(JSON.stringify(['NOWEB-existing-link-invite-v1',key.id]))));
            }
            if(op==='prepare'&&prepared)return fail(409);
            const preflight=await inspect(s,signal);
            if(op==='observe')return respond(preflight.proof);
            if(preflight.proof.eligibility!=='Eligible')return respond({observation:preflight.proof,ticket:null});
            const ticket=randomBytes(32).toString('hex');
            prepared={ticket,scope:s,code:preflight.code,recipient:preflight.recipient,owner:preflight.owner,expires:now()+TTL};
            setTimeout(()=>{if(prepared?.ticket===ticket)prepared=null;},TTL).unref();
            return respond({observation:preflight.proof,ticket});
        }catch{
            if(op==='commit')return respond(result(submitted?'Unknown':'RefusedBeforeSubmit'));
            return fail(503);
        }finally{busy=false;}
    };
}
module.exports={catalogInvitation,checkedBindings,membership};
