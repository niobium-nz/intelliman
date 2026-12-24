// Dedicated administration-only adapter for an exclusively owned, selected catalog slot.
// Mount ownership and claim lifecycle are supplied by the existing catalog supervisor.
// Never run alongside the normal sender with the same session volume.
'use strict';
const assert = require('node:assert/strict');
const {createHash,timingSafeEqual} = require('node:crypto');
const groupId = /^[0-9]{1,32}(-[0-9]{1,32})?@g\.us$/;
const participant = /^[0-9]{1,32}@(lid|c\.us|s\.whatsapp\.net)$/;
const equal = (a,b) => typeof a==='string' && Buffer.byteLength(a)===Buffer.byteLength(b) && timingSafeEqual(Buffer.from(a),Buffer.from(b));

function createGroupAdminCatalog({vendor,verifyOwned,slot,fingerprint,groups,key}) {
    assert.match(slot,/^im-[a-f0-9]{32}$/);
    assert.match(fingerprint,/^[0-9a-f]{64}$/);
    assert.match(key,/^[0-9a-f]{64}$/);
    assert.ok(Array.isArray(groups)&&groups.length>0&&groups.every(g=>groupId.test(g))&&new Set(groups).size===groups.length);
    assert.equal(typeof verifyOwned,'function');
    const allowed=new Set(groups), prefix='/api/sessions/'+slot;
    const json = async (path,signal) => {
        const result=await vendor(path,'GET',undefined,signal);
        assert.equal(result.status,200);
        return result.json();
    };
    async function account(signal) {
        assert.equal(await verifyOwned(signal),true);
        const session=await json(prefix,signal);
        assert.equal(session.name,slot); assert.equal(session.status,'WORKING');
        assert.equal(session.config?.noweb?.store?.enabled,false);
        assert.ok(session.config.webhooks==null||Array.isArray(session.config.webhooks)&&!session.config.webhooks.length);
        const me=await json(prefix+'/me',signal);
        assert.match(me.id,participant);
        assert.equal(createHash('sha256').update(me.id.replace(/@s\.whatsapp\.net$/,'@c.us')).digest('hex'),fingerprint);
        return session;
    }
    return async ({method,path,apiKey,body,signal})=>{
        if (!equal(apiKey,key)) return new Response(null,{status:403});
        try {
            const session=await account(signal);
            let result;
            if(method==='GET' && path==='/api/sessions/default' && body===undefined)
                result=Response.json({name:'default',status:session.status});
            else if(method==='GET' && path==='/api/server/version' && body===undefined)
                result=await vendor(path,method,undefined,signal);
            else {
                const match=/^\/api\/default\/groups\/([^/]+)\/participants\/(v2|join-requests|join-requests\/approve|remove)$/.exec(path);
                assert.ok(match);
                const group=decodeURIComponent(match[1]), operation=match[2];
                assert.ok(groupId.test(group)&&allowed.has(group));
                const mutation=operation==='join-requests/approve'||operation==='remove';
                if(mutation) {
                    assert.equal(method,'POST');
                    assert.ok(body&&Object.keys(body).length===1&&Array.isArray(body.participants)&&body.participants.length>=1&&body.participants.length<=20);
                    assert.ok(body.participants.every(p=>p&&Object.keys(p).length===1&&participant.test(p.id)));
                    const ids=body.participants.map(p=>p.id.replace(/@s\.whatsapp\.net$/,'@c.us'));
                    assert.equal(new Set(ids).size,ids.length);
                } else {assert.equal(method,'GET');assert.equal(body,undefined);}
                result=await vendor('/api/'+slot+'/groups/'+encodeURIComponent(group)+'/participants/'+operation,method,body,signal);
            }
            assert.equal(await verifyOwned(signal),true);
            // On an uncertain mutation, the original outcome is not retried.
            const headers=new Headers({'Cache-Control':'no-store'});
            const type=result.headers.get('Content-Type'); if(type)headers.set('Content-Type',type);
            if(result.ok){headers.set('X-Intelliman-Catalog-Account',fingerprint);headers.set('X-Intelliman-Guard','group-admin-v1');}
            return new Response(result.body,{status:result.status,headers});
        } catch {return new Response(null,{status:503,headers:{'Cache-Control':'no-store'}});}
    };
}
// Node HTTP adapter for the existing exclusive catalog supervisor. No
// separate public listener or credential; the owning process binds loopback.
function administrationHandler({secret,start,ready,adapter}) {
    return async (req,res)=>{
        const fail=status=>res.writeHead(status,{'Cache-Control':'no-store'}).end();
        if(!equal(req.headers['x-api-key'],secret)) return fail(403);
        const method=req.method,path=req.url;
        if(method==='GET'&&['/api/server/version','/api/sessions/default'].includes(path))start();
        if(!ready())return fail(503);
        const controller=new AbortController();
        res.on('close',()=>controller.abort());
        const signal=AbortSignal.any([controller.signal,AbortSignal.timeout(18000)]);
        let body;
        if(method==='POST'){
            if(!/^application\/json(;|$)/i.test(req.headers['content-type']||''))return fail(400);
            let raw='';for await(const chunk of req.setEncoding('utf8')){raw+=chunk;if(raw.length>8192)return fail(413);}
            try{body=JSON.parse(raw);}catch{return fail(400);}
        }
        const result=await adapter({method,path,apiKey:secret,body,signal});
        if(result.headers.get('Content-Length')>262144)return fail(503);
        const reader=result.body?.getReader();const buffers=[];let size=0;
        if(reader)while(true){const next=await reader.read();if(next.done)break;size+=next.value.length;if(size>262144){await reader.cancel();return fail(503);}buffers.push(Buffer.from(next.value));}
        res.writeHead(result.status,Object.fromEntries(result.headers));res.end(Buffer.concat(buffers));
    };
}
module.exports={createGroupAdminCatalog,administrationHandler};
