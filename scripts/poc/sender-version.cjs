// IM-102 #8. Read the public Web revision once per authorized WAHA startup.
'use strict';

async function senderWebVersion(request = fetch) {
    const baseline = 1059572155;
    const fallback = '2.3000.' + baseline;
    try {
        const response = await request('https://web.whatsapp.com/sw.js', {
            credentials: 'omit', redirect: 'error', cache: 'no-store', signal: AbortSignal.timeout(4000)
        });
        if (response.status !== 200 || response.redirected) {
            await response.body?.cancel();
            return fallback;
        }
        // Never run the downloaded script or pass its text to the vendor.
        const parts = [];
        let size = 0;
        for await (const chunk of response.body) {
            size += chunk.byteLength;
            if (size > 256 * 1024) return fallback;
            parts.push(chunk);
        }
        const text = Buffer.concat(parts).toString('utf8').replaceAll('\\', '');
        const matches = [...text.matchAll(/"client_revision"\s*:\s*(1\d{9})\s*[,}]/g)];
        if (matches.length === 1 && Number(matches[0][1]) >= baseline) {
            return '2.3000.' + matches[0][1];
        }
    } catch {
        // Timeouts, connection errors and unexpected bodies keep the reviewed baseline.
    }
    return fallback;
}

module.exports = senderWebVersion;
