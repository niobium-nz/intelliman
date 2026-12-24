'use strict';
const assert=require('node:assert/strict');
const {test}=require('node:test');
const {PassThrough}=require('node:stream');
const {observe,stage}=require('./catalog-pause-observer.cjs');
test('only selected fixed lifecycle stage names and elapsed times leave the parser',()=>{
    const stream=new PassThrough();const out=[];
    observe(stream,x=>out.push(x));
    stream.write('{"msg":"Saving creds before sto');
    stream.write('pping...","session":"fictional-private-slot","extra":"fictional-secret"}\n');
    stream.write('{"msg":"Creds saved","auth":"fictional-private"}\n');
    stream.write('{"msg":"WebSocket did not close in 3000ms, terminating it: fictional-private-error"}\n');
    stream.write('{"msg":"incoming payload fictional-private-message"}\n');
    stream.write('{"msg":"Session has been stopped.","session":"fictional"}\n');
    assert.deepEqual(out.map(x=>x.replace(/ elapsedMs=\d+$/,'')),[
        'IM-CATALOG-PAUSE stage=credentials-save-enter','IM-CATALOG-PAUSE stage=credentials-save-return',
        'IM-CATALOG-PAUSE stage=socket-close-timeout','IM-CATALOG-PAUSE stage=manager-stop-return'
    ]);
    assert.ok(out.every(x=>!x.includes('fictional')));
});
test('oversized and incomplete provider log lines are dropped, later complete timing markers recover',()=>{
    const stream=new PassThrough(),out=[];
    observe(stream,x=>out.push(x));
    stream.write(Buffer.alloc(20000,65));
    stream.write('{"msg":"Creds saved"}\n');
    assert.equal(out.length,0);
    stream.write('{"msg":"Failed to close NOWEB auth store"}\n');
    assert.equal(out.length,1);
    assert.match(out[0],/^IM-CATALOG-PAUSE stage=auth-store-close-fault elapsedMs=\d+$/);
    assert.equal(stage('raw private log'),null);
    assert.equal(stage('{"msg":"Session has been stopped. additional data"}'),null);
});
