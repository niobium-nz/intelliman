// TEST-only provider-free post-shutdown evidence. No session contents or marker
// contents are opened. This process cannot remove a marker or start WAHA.
'use strict';
const fs=require('node:fs/promises');
const assert=require('node:assert/strict');
async function inspect(root,slot) {
    assert.match(slot,/^im-[a-f0-9]{32}$/);
    async function exists(path,dir=false) {
        try {
            const s=await fs.lstat(path);
            assert.ok(dir?s.isDirectory():s.isFile()&&s.size>0);
            return true;
        } catch(error) {
            if(error.code==='ENOENT')return false;
            throw error;
        }
    }
    return {ownerPresent:await exists(root+'/owner',true),
        slotConfig:await exists(root+'/noweb/'+slot+'/.waha.session.config.json'),
        slotCredentials:await exists(root+'/noweb/'+slot+'/creds.json')};
}
async function mainReadback() {
    try {
        assert.equal(process.pid,1);
        assert.equal(process.env.INTELLIMAN_SENDER_MODE,'operator');
        const root='/mnt/sender';
        const mounts=await fs.readFile('/proc/self/mountinfo','utf8');
        assert.ok(mounts.split('\n').some(line=>line.split(' ')[4]===root&&line.includes(' - cifs ')));
        const result=await inspect(root,process.env.INTELLIMAN_CATALOG_SLOT||'');
        console.log('IM-STOPPED-CLAIM '+JSON.stringify(result));
    } catch { console.log('IM-STOPPED-CLAIM refused'); }
    // Keep the diagnostic inert while its fixed receipt is read, then permit
    // container control-plane shutdown; no network, child process or auth file read.
    setInterval(()=>{},1000);
}
module.exports={inspect,mainReadback};
