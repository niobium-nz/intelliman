'use strict';
const assert=require('node:assert/strict');
const test=require('node:test');
const {readback}=require('./catalog-pause-status-readback.cjs');
const slot='im-'+'a'.repeat(32),key='a'.repeat(40);
const version={version:'2026.11.1',engine:'NOWEB'};
const stopped={name:slot,status:'STOPPED',config:{noweb:{store:{enabled:false}},webhooks:[]},
    me:{id:'fictional-private-id'}};
test('extended readback only reads the selected known provider and reports state',async()=>{
    let count=0, t=0;
    const result=await readback(slot,key,async (url,options)=>{
        assert.equal(options.method,undefined);
        assert.equal(options.headers['X-Api-Key'],key);
        assert.equal(url,'http://127.0.0.1:3108/'+(count===0?'api/version':'api/sessions/'+slot));
        t+=58000;
        return Response.json(count++===0?version:stopped);
    },()=>t);
    assert.deepEqual(result,{state:'STOPPED',elapsedMs:116000});
    assert.equal(count,2);
});
test('mismatched slot, engine, configuration and failure never claim stopped',async()=>{
    for(const [v,s] of [
        [{...version,engine:'WEBJS'},stopped],
        [version,{...stopped,name:'im-'+'b'.repeat(32)}],
        [version,{...stopped,config:{noweb:{store:{enabled:true}}}}],
        [version,{...stopped,config:{...stopped.config,webhooks:[{}]}}],
        [version,null]
    ]){
        let count=0;
        const response=await readback(slot,key,async()=>count++===0?Response.json(v):
            s===null?new Response(null,{status:503}):Response.json(s),()=>0);
        assert.equal(response.state,'Unavailable');
    }
});
