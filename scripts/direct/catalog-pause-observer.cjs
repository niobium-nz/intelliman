// #173: allowlisted stage observations for a TEST catalog stop investigation.
// Never forward a provider log line, session identity, error details or message.
'use strict';
const {performance} = require('node:perf_hooks');
const MAX_LINE = 16 * 1024;
const stages = new Map([
    ['Stopping session...', 'manager-stop-enter'],
    ['Saving creds before stopping...', 'credentials-save-enter'],
    ['Creds saved', 'credentials-save-return'],
    ['Failed to save creds', 'credentials-save-fault'],
    ['Failed to close NOWEB store', 'data-store-close-fault'],
    ['Failed to close NOWEB auth store', 'auth-store-close-fault'],
    ['Error while stopping session', 'manager-stop-fault'],
    ['Session has been stopped.', 'manager-stop-return']
]);

function stage(line) {
    let row;
    try { row=JSON.parse(line); } catch {return null;}
    if (!row || typeof row.msg!=='string') return null;
    if (stages.has(row.msg)) return stages.get(row.msg);
    if (row.msg.startsWith('WebSocket did not close in 3000ms, terminating it:')) return 'socket-close-timeout';
    return null;
}

// Each stream has its own bounded parser. A partial/oversized line is never
// printed or retained beyond 16 KiB. Use a single monotonic clock for both.
function observe(stream, emit, start=performance.now()) {
    let buffer=Buffer.alloc(0), dropping=false;
    stream.on('data', chunk => {
        chunk=Buffer.from(chunk);
        let from=0;
        while(from<chunk.length) {
            const newline=chunk.indexOf(10,from);
            const end=newline===-1?chunk.length:newline;
            const part=chunk.subarray(from,end);
            if (!dropping) {
                if (buffer.length+part.length>MAX_LINE) {
                    buffer=Buffer.alloc(0);dropping=true;
                } else buffer=Buffer.concat([buffer,part]);
            }
            if (newline===-1) break;
            if (!dropping) {
                const value=stage(buffer.toString('utf8'));
                if (value) emit('IM-CATALOG-PAUSE stage='+value+' elapsedMs='+Math.round(performance.now()-start));
            }
            buffer=Buffer.alloc(0);dropping=false;from=newline+1;
        }
    });
}
module.exports={stage,observe};
