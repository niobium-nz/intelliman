'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {Readable}=require('node:stream');
const {EventEmitter}=require('node:events');
const {createHash}=require('node:crypto');
const {catalogInvitation}=require('./catalog-invitation.cjs');
const {invitationStartupBindings}=require('./catalog-worker-runtime.cjs');
const slot='im-'+'a'.repeat(32),group='12345@g.us',secret='b'.repeat(64),code='FictionalInviteCode',mobileNumber='+12025550100';
const hash=v=>createHash('sha256').update(v,'utf8').digest('hex');
const fingerprint=hash('900@c.us'),existingLinkDigest=hash('https://chat.whatsapp.com/'+code);
const scope={group,accountFingerprint:fingerprint,existingLinkDigest,mobileNumber};
function fixture(options={}) {
    const calls=[];let now=1000,starts=0,ready=options.ready!==false,posts=0,meReads=0;
    const vendor=async(path,method,data)=>{
        calls.push({path,method});
        if(method==='POST'){
            assert.equal(path,'/api/sendText');posts++;
            assert.deepEqual(data,{session:slot,chatId:mobileNumber.slice(1)+'@c.us',text:'You are invited to join this WhatsApp group if you wish: https://chat.whatsapp.com/'+code,linkPreview:false});
            if(options.lost)throw Error('fictional lost reply');
            return Response.json({key:{id:'fiction-receipt',remoteJid:options.badReceipt?'999@lid':mobileNumber.slice(1)+'@s.whatsapp.net',fromMe:true}},{status:201});
        }
        assert.equal(method,'GET');assert.equal(data,undefined);
        if(path==='/api/server/version')return Response.json({version:'2026.11.1',engine:'NOWEB'});
        if(path==='/api/sessions/'+slot)return Response.json({name:slot,status:'WORKING',config:{noweb:{store:{enabled:false}},webhooks:[]}});
        if(path==='/api/sessions/'+slot+'/me'){meReads++;return Response.json({id:options.changed&&meReads>=3?'999@c.us':'900@s.whatsapp.net',lid:'901@lid'});}
        if(path==='/api/'+slot+'/groups/'+encodeURIComponent(group)+'/participants/v2')
            return Response.json([{id:'901@lid',pn:'900@c.us',role:options.notAdmin||options.revokedAdmin&&meReads>=3?'participant':'admin'},
                {id:'902@lid',pn:options.unmapped?null:options.member||options.joined&&meReads>=3?mobileNumber.slice(1)+'@c.us':'903@c.us',role:'participant'}]);
        if(path==='/api/'+slot+'/groups/'+encodeURIComponent(group)+'/invite-code')
            return new Response(options.rotated&&meReads>=3?'NewFictionalCode':code,{headers:{'content-type':'text/html'}});
        if(path==='/api/contacts/check-exists?phone='+mobileNumber.slice(1)+'&session='+slot)
            return Response.json({numberExists:true,chatId:options.lid?'902@lid':mobileNumber.slice(1)+'@c.us'});
        throw Error('unexpected fixture path');
    };
    const handler=catalogInvitation({secret,slot,fingerprint,bindings:options.bindings??[{group,existingLinkDigest}],ready:()=>ready,
        start:()=>{starts++;},verify:async()=>{if(options.mountLost)throw Error('fixture ownership lost');},vendor,now:()=>now});
    async function invoke(op,body=scope,key=secret,method='POST',path='/api/intelliman/invitation/'+op){
        const req=Readable.from([JSON.stringify(body)]);Object.assign(req,{url:path,method,headers:{'x-api-key':key,'content-type':'application/json'}});
        const res=new EventEmitter();res.writeHead=(code,headers)=>Object.assign(res,{code,headers});res.end=body=>{res.data=body?JSON.parse(body):null;};
        await handler(req,res);return res;
    }
    return {invoke,calls,get posts(){return posts;},get starts(){return starts;},setNow:v=>now=v};
}
test('dedicated guard accepts only exact owner group and returns one-use private acceptance',async()=>{
    const f=fixture();
    const observed=await f.invoke('observe');
    assert.equal(observed.code,200);assert.deepEqual(observed.data,{eligibility:'Eligible',owningIdentityVerified:true,linkVerified:true});
    assert.equal(observed.headers['X-Intelliman-Guard'],'invitation-v1');assert.equal(observed.headers['X-Intelliman-Catalog-Account'],fingerprint);
    const p=await f.invoke('prepare');assert.equal(p.code,200);assert.match(p.data.ticket,/^[a-f0-9]{64}$/);
    assert.equal(f.posts,0);assert.equal((await f.invoke('prepare')).code,409);
    const done=await f.invoke('commit',{ticket:p.data.ticket});
    assert.equal(done.data.outcome,'Accepted');assert.match(done.data.receiptDigest,/^[a-f0-9]{64}$/);
    assert.equal(f.posts,1);
    assert.equal((await f.invoke('commit',{ticket:p.data.ticket})).data.outcome,'RefusedBeforeSubmit');
    assert.equal(f.posts,1);assert.equal(f.starts,0);
    for(const r of [observed,p,done])assert.ok(!JSON.stringify(r.data).includes(mobileNumber)&&!JSON.stringify(r.data).includes(code));
});
test('unauthorized/malformed/foreign scopes and ordinary relay endpoints never start or call provider',async()=>{
    const f=fixture({ready:false});
    for(const [body,key,method,path] of [
        [scope,'c'.repeat(64),'POST',undefined],[{...scope,group:'999@g.us'},secret,'POST',undefined],
        [{...scope,existingLinkDigest:'c'.repeat(64)},secret,'POST',undefined],[{...scope,text:'arbitrary'},secret,'POST',undefined],
        [scope,secret,'GET',undefined],[scope,secret,'POST','/api/sendText'],[scope,secret,'GET','/api/sessions/default/me'],
        [scope,secret,'POST','/api/default/groups/12345@g.us/participants/add'],
        [{ticket:'c'.repeat(64)},secret,'POST','/api/intelliman/invitation/commit']
    ])assert.notEqual((await f.invoke('observe',body,key,method,path)).code,200);
    assert.equal(f.calls.length,0);assert.equal(f.starts,0);
    assert.equal((await f.invoke('observe')).code,503);assert.equal(f.starts,1);assert.equal(f.calls.length,0);
});
test('unknown LID, non-admin, member, changed link/account, expired ticket or lost mount refuse',async()=>{
    for(const options of [{notAdmin:true},{unmapped:true},{lid:true},{member:true},{mountLost:true}]){
        const f=fixture(options);const p=await f.invoke('prepare');assert.ok(p.code!==200||p.data.ticket===null);assert.equal(f.posts,0);
    }
    for(const options of [{changed:true},{rotated:true},{revokedAdmin:true},{joined:true},{}]){
        const f=fixture(options);const p=await f.invoke('prepare');assert.ok(p.data.ticket);
        if(Object.keys(options).length===0)f.setNow(11000);
        const r=await f.invoke('commit',{ticket:p.data.ticket});assert.equal(r.data.outcome,'RefusedBeforeSubmit');assert.equal(f.posts,0);
    }
});
test('uncertain or mismatched provider acceptance consumes ticket; no repeat',async()=>{
    for(const options of [{lost:true},{badReceipt:true}]){
        const f=fixture(options);const p=await f.invoke('prepare');
        const r=await f.invoke('commit',{ticket:p.data.ticket});assert.equal(r.data.outcome,'Unknown');
        assert.equal((await f.invoke('commit',{ticket:p.data.ticket})).data.outcome,'RefusedBeforeSubmit');assert.equal(f.posts,1);
    }
});

for(const [scope,app] of [['TEST','fictional-orchid'],['PROD','fictional-maple']]){
    test('actual supervisor startup and guard use the same explicit hosted role: '+scope,async()=>{
        const env={INTELLIMAN_INVITATION_ENABLED:'true',INTELLIMAN_INVITATION_SCOPE:scope,
            INTELLIMAN_INVITATION_OWNING_APP:app,CONTAINER_APP_NAME:app,
            INTELLIMAN_INVITATION_BINDINGS:JSON.stringify([{group,existingLinkDigest}])};
        const bindings=invitationStartupBindings(env);
        assert.deepEqual(invitationStartupBindings({...env,INTELLIMAN_INVITATION_BINDINGS:
            JSON.stringify([{existingLinkDigest,group}],null,2)}),[{existingLinkDigest,group}]);
        const f=fixture({bindings});
        assert.equal((await f.invoke('observe')).data.eligibility,'Eligible');
        const p=await f.invoke('prepare');
        assert.ok(p.data.ticket);assert.equal(f.posts,0);
        assert.equal((await f.invoke('commit',{ticket:p.data.ticket})).data.outcome,'Accepted');
        assert.equal(f.posts,1);
        assert.equal((await f.invoke('commit',{ticket:p.data.ticket})).data.outcome,'RefusedBeforeSubmit');
        assert.equal(f.posts,1);
        for(const patch of [{INTELLIMAN_INVITATION_SCOPE:'LOCAL'},{INTELLIMAN_INVITATION_SCOPE:undefined},
            {INTELLIMAN_INVITATION_STAGE:scope,INTELLIMAN_INVITATION_SCOPE:undefined},
            {INTELLIMAN_INVITATION_ENABLED:'false'},{CONTAINER_APP_NAME:'foreign-app'},
            {CONTAINER_APP_NAME:undefined},{INTELLIMAN_INVITATION_OWNING_APP:'bad--appname',CONTAINER_APP_NAME:'bad--appname'},
            {INTELLIMAN_INVITATION_OWNING_APP:[app],CONTAINER_APP_NAME:[app]},
            {INTELLIMAN_INVITATION_BINDINGS:undefined},{INTELLIMAN_INVITATION_BINDINGS:[]},
            {INTELLIMAN_INVITATION_BINDINGS:'[]'},{INTELLIMAN_INVITATION_BINDINGS:'fictional non-json private detail'},
            {INTELLIMAN_INVITATION_BINDINGS:'null'},{INTELLIMAN_INVITATION_BINDINGS:' '.repeat(32*1024+1)},
            {INTELLIMAN_INVITATION_BINDINGS:JSON.stringify([{group,existingLinkDigest:'invalid'}])},
            {INTELLIMAN_INVITATION_BINDINGS:JSON.stringify([{group:[group],existingLinkDigest}])},
            {INTELLIMAN_INVITATION_BINDINGS:JSON.stringify([{group,existingLinkDigest:[existingLinkDigest]}])},
            {INTELLIMAN_INVITATION_BINDINGS:JSON.stringify([{group:group+'\n',existingLinkDigest}])},
            {INTELLIMAN_INVITATION_BINDINGS:JSON.stringify([{group,existingLinkDigest:existingLinkDigest+'\n'}])},
            {INTELLIMAN_INVITATION_BINDINGS:JSON.stringify([{group,existingLinkDigest,extra:true}])},
            {INTELLIMAN_INVITATION_BINDINGS:JSON.stringify([{group,existingLinkDigest},{group,existingLinkDigest}])},
            {INTELLIMAN_INVITATION_BINDINGS:'[{"group":"'+group+'","group":"'+group+'","existingLinkDigest":"'+existingLinkDigest+'"}]'},
            {INTELLIMAN_INVITATION_BINDINGS:'[{"group":"'+group+'","existingLinkDigest":"'+existingLinkDigest+'","existingLinkDigest":"'+existingLinkDigest+'"}]'},
            {INTELLIMAN_INVITATION_BINDINGS:'[{"group":"'+group+'","\\u0067roup":"'+group+'","existingLinkDigest":"'+existingLinkDigest+'"}]'}]){
            assert.throws(()=>invitationStartupBindings({...env,...patch}),{message:'Invitation startup refused.'});
        }
    });
}
