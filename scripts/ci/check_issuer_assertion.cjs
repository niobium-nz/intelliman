// IM-111 (#17). Offline verification from the four TEST public documents and a disposable pod.
'use strict';
const crypto = require('node:crypto');
const fs = require('node:fs');
const assert = require('node:assert/strict');

try {
    const {token, discovery, jwks, binding, role, operation} = JSON.parse(fs.readFileSync(0, 'utf8'));
    assert(['storage', 'publisher'].includes(role) && ['project', 'maintain'].includes(operation));
    assert(binding.issuer.endsWith('/intelliman-edge-test/' + role + '/'));
    const lifetime = role === 'publisher' && operation === 'maintain' ? 900 : 600;
    const segments = token.split('.');
    assert.equal(segments.length, 3);
    const [header, body, signature] = segments;
    const options = JSON.parse(Buffer.from(header, 'base64url'));
    assert.equal(discovery.issuer, binding.issuer);
    assert.equal(discovery.jwks_uri, binding.issuer + 'openid/v1/jwks');
    assert.deepEqual(discovery.id_token_signing_alg_values_supported, ['RS256']);
    assert.equal(jwks.keys.length, 1);
    const key = jwks.keys[0];
    assert.equal(options.alg, 'RS256');
    assert.equal(options.kid, key.kid);
    assert.equal(key.alg, 'RS256');
    assert.equal(key.use, 'sig');
    const publicKey = crypto.createPublicKey({format: 'jwk', key});
    assert(crypto.verify('sha256', Buffer.from(header + '.' + body, 'ascii'),
        {key: publicKey, padding: crypto.constants.RSA_PKCS1_PADDING}, Buffer.from(signature, 'base64url')));
    const claims = JSON.parse(Buffer.from(body, 'base64url'));
    assert.equal(claims.iss, binding.issuer);
    assert.equal(claims.sub, binding.subject);
    assert.equal(claims.aud, 'api://AzureADTokenExchange');
    const now = Math.floor(Date.now() / 1000);
    assert(claims.nbf === claims.iat && claims.iat <= now && now < claims.exp && claims.exp - claims.iat === lifetime);
} catch {
    process.exitCode = 2;
}
