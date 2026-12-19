// Require verified TLS on both local endpoints before starting a publisher.
'use strict';
const tls = require('node:tls');
const ca = require('node:fs').readFileSync('/ssl/server.crt');
for (const [port, service] of [[10443, 'blob'], [10445, 'table']]) {
    const socket = tls.connect({
        host: '127.0.0.1', port, ca, servername: 'devstoreaccount1.' + service + '.localhost',
    }, () => socket.end());
    socket.setTimeout(1000, () => process.exit(1));
}
