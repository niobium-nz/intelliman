'use strict';
const {test}=require('node:test');const assert=require('node:assert/strict');const {createHash}=require('node:crypto');
const {createGroupAdminCatalog}=require('./group-admin-catalog.cjs');
const slot='im-'+'1'.repeat(32), fingerprint=createHash('sha256').update('900@c.us').digest('hex'), key='a'.repeat(64), group='100-10@g.us';
function fixture(){
    const calls=[];const state={owned:true,identity:'900@s.whatsapp.net'};
    const vendor=async(path,method,body)=>{
        calls.push({path,method,body});
        if(path==='/api/sessions/'+slot)return Response.json({name:slot,status:'WORKING',config:{noweb:{store:{enabled:false}},webhooks:[]}});
        if(path.endsWith('/me'))return Response.json({id:state.identity});
        return Response.json([]);
    };
    return {calls,state,run:createGroupAdminCatalog({vendor,verifyOwned:async()=>state.owned,slot,fingerprint,groups:[group],key})};
}
test('named slot and exact account proof, only scoped administration paths',async()=>{
    const f=fixture();const read=await f.run({method:'GET',path:'/api/default/groups/100-10%40g.us/participants/v2',apiKey:key});
    assert.equal(read.status,200);assert.equal(read.headers.get('X-Intelliman-Catalog-Account'),fingerprint);
    assert.equal(f.calls.at(-1).path,'/api/'+slot+'/groups/100-10%40g.us/participants/v2');
    const m=await f.run({method:'POST',path:'/api/default/groups/100-10%40g.us/participants/remove',apiKey:key,body:{participants:[{id:'902@lid'}]}});
    assert.equal(m.status,200);assert.equal(f.calls.at(-1).method,'POST');
});
test('wrong credential, owner, account, group, operation or body cannot submit',async()=>{
    const f=fixture(),req={method:'POST',path:'/api/default/groups/100-10%40g.us/participants/remove',apiKey:key,body:{participants:[{id:'902@lid'}]}};
    assert.equal((await f.run({...req,apiKey:'bad'})).status,403);assert.equal(f.calls.length,0);
    f.state.owned=false;assert.equal((await f.run(req)).status,503);assert.equal(f.calls.length,0);
    f.state.owned=true;f.state.identity='901@lid';assert.equal((await f.run(req)).status,503);
    f.state.identity='900@s.whatsapp.net';
    for(const bad of [{...req,path:'/api/default/groups/999%40g.us/participants/remove'},{...req,path:'/api/sendText'},{...req,body:{participants:[{id:'902@lid',other:1}]}},{...req,body:{participants:[{id:'1@c.us'},{id:'1@s.whatsapp.net'}]}}])
        assert.equal((await f.run(bad)).status,503);
    assert.ok(f.calls.every(c=>c.method==='GET'));
});
