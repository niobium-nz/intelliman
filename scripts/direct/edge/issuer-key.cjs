// IM-111 (#17). Called only by local_issuer.py with private pipes on both sides.
'use strict';
const crypto = require('node:crypto');
const fs = require('node:fs');

try {
    if (!fs.fstatSync(0).isFIFO() && !fs.fstatSync(0).isSocket()) throw Error();
    if (!fs.fstatSync(1).isFIFO() && !fs.fstatSync(1).isSocket()) throw Error();
    const request = JSON.parse(fs.readFileSync(0, 'utf8'));
    const key = crypto.createPublicKey(request.publicKey);
    const pem = key.export({format: 'pem', type: 'spki'});
    if (pem !== request.publicKey || key.asymmetricKeyType !== 'rsa' ||
        ![2048, 3072, 4096].includes(key.asymmetricKeyDetails.modulusLength)) throw Error();
    const {kty, n, e} = key.export({format: 'jwk'});
    const spki = key.export({format: 'der', type: 'spki'});
    const kid = crypto.createHash('sha256').update(spki).digest('base64url');
    if (request.action === 'public') {
        process.stdout.write(JSON.stringify({kty, n, e, kid, use: 'sig', alg: 'RS256'}));
    } else if (request.action === 'sign') {
        const privateKey = crypto.createPrivateKey(request.privateKey);
        if (!key.equals(crypto.createPublicKey(privateKey))) throw Error();
        const signature = crypto.sign('sha256', Buffer.from(request.data, 'ascii'),
            {key: privateKey, padding: crypto.constants.RSA_PKCS1_PADDING});
        process.stdout.write(signature.toString('base64url'));
    } else throw Error();
} catch {
    process.exitCode = 2;
}
