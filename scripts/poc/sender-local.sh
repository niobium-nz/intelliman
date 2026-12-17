#!/usr/bin/env bash
# IM-102 #8. Only a new disposable volume with networking disabled. No real credentials.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
fault=${1:-owner}
[[ $fault == owner || $fault == readonly ]]
image=docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf
if [[ -n ${WAHA_POC_LOCAL_IMAGE_ID:-} ]]; then
    [[ $WAHA_POC_LOCAL_IMAGE_ID =~ ^sha256:[a-f0-9]{64}$ ]]
    image=$WAHA_POC_LOCAL_IMAGE_ID
fi
volume=$(docker volume create)
containers=()
cleanup() {
    for id in "${containers[@]}"; do docker container rm -f "$id" >/dev/null 2>&1 || true; done
    docker volume rm "$volume" >/dev/null
}
trap cleanup EXIT
INTELLIMAN_OBSERVER=$(openssl rand -hex 32)
export INTELLIMAN_OBSERVER

# Substitute the Linux mount report in this isolated local test. Count completed vendor POST
# requests without printing the URL or body. Simulate linked inventory only after real startup.
prelude=$(cat <<'JS'
const stub = require('node:fs/promises'), original = stub.readFile;
stub.readFile = (path, ...args) => path === '/proc/self/mountinfo'
    ? Promise.resolve('0 0 0 / /mnt/sender mode - cifs fake share') : original(path, ...args);
const rawFetch = globalThis.fetch;
globalThis.fetch = async (...args) => {
    if (require('node:fs').existsSync('/tmp/synthetic-inventory')) {
        const path = new URL(args[0]).pathname;
        const fixtures = {
            '/api/sessions/default': {name:'default', status:'WORKING'},
            '/api/sessions/default/me': {id:'100@c.us'},
            '/api/default/groups': {'101@g.us': {id:'101@g.us', subject:'Lab', announce:false,
                participants:[{id:'100@c.us',admin:'admin'}, {id:'102@lid',admin:'superadmin'}]}},
            '/api/default/groups/count': {count:1}
        };
        if (args[1]?.method !== 'GET' || !Object.hasOwn(fixtures, path)) throw Error();
        await stub.appendFile('/tmp/synthetic-inventory', '1');
        if (path === '/api/default/groups') {
            await require('node:timers/promises').setTimeout(250);
        }
        return Response.json(fixtures[path]);
    }
    const response = await rawFetch(...args);
    if (args[1]?.method === 'POST' && response.ok) await stub.appendFile('/tmp/test-requests', '1');
    return response;
};
JS
)
script=$(cat scripts/poc/sender-destinations.cjs scripts/poc/sender-version.cjs scripts/poc/sender.cjs)
launch() {
    id=$(docker run -d --network none --log-driver none --read-only --cap-drop ALL \
        --security-opt no-new-privileges --tmpfs /tmp:rw,nosuid,nodev,mode=1777 \
        --mount type=volume,source="$volume",target=/mnt/sender --env INTELLIMAN_OBSERVER \
        --entrypoint /usr/local/bin/node "$image" --eval "$prelude"$'\n'"$script")
    containers+=("$id")
}
check() {
    docker exec -i "$1" /usr/local/bin/node - "$2" <<'JS'
const assert = require('node:assert/strict');
const {chmodSync, existsSync, readFileSync, readdirSync, renameSync} = require('node:fs');
const {setTimeout: wait} = require('node:timers/promises');
const phase = process.argv[2];
const share = '/mnt/sender';
const posts = '/tmp/test-requests';
const get = (path, auth = true, method = 'GET') => fetch('http://127.0.0.1:3000/api/' + path, {
    method, headers: {'x-api-key': auth ? process.env.INTELLIMAN_OBSERVER : 'DENIED'}, redirect: 'error'
});
(async () => {
    if (phase === 'readonly') return chmodSync(share + '/noweb/default', 0o500);
    if (phase === 'owner') return renameSync(share + '/owner', share + '/missing');
    if (phase === 'busy') return assert.ok(!existsSync(posts));
    if (phase !== 'restored') {
        for (let i = 0; ; i++) {
            try {
                assert.equal((await get('sessions/default', false)).status, 403);
                break;
            } catch (error) {
                if (error.cause?.code !== 'ECONNREFUSED' || i === 24) throw error;
                await wait(100);
            }
        }
        assert.equal((await get('default/auth/qr')).status, 503);
        assert.equal((await get('intelliman/destinations')).status, 503);
        assert.equal((await get('intelliman/destinations', false)).status, 403);
        assert.equal((await get('intelliman/destinations', true, 'POST')).status, 403);
        assert.equal((await get('intelliman/destinations?raw=true')).status, 403);
        assert.equal((await get('default/groups')).status, 403);
        assert.equal((await get('sessions/default/start', true, 'POST')).status, 403);
        assert.equal((await get('sessions/default/me')).status, 403);
        if (phase === 'holder') assert.ok(!existsSync(share + '/owner'));
    }
    for (let i = 0; i < 100; i++) {
        const response = await get('sessions/default');
        assert.equal(response.status, 200);
        const state = await response.json();
        assert.deepEqual(Object.keys(state).sort(), ['name','status']);
        if (phase === 'peer') return assert.equal(state.status, 'STARTING');
        if (existsSync(posts) && readFileSync(posts, 'utf8') === (phase === 'holder' ? '11' : '1')) {
            assert.ok(existsSync(share + '/noweb/default/.waha.session.config.json'));
            assert.ok(!readdirSync(share, {recursive: true}).some(name => name.includes('sqlite')));
            const inventory = 'intelliman/destinations';
            assert.equal((await get(inventory)).status, 503);
            const marker = '/tmp/synthetic-inventory';
            require('node:fs').writeFileSync(marker, '');
            const responses = await Promise.all([get(inventory), get(inventory)]);
            assert.deepEqual(responses.map(result => result.status).sort(), [200,503]);
            const response = responses.find(result => result.ok);
            assert.equal(await responses.find(result => !result.ok).text(), '');
            assert.equal(response.headers.get('cache-control'), 'no-store');
            const output = await response.text();
            assert.doesNotMatch(output, /@|participants|phoneNumber|admin/);
            const rows = JSON.parse(output);
            assert.equal(rows.length, 1);
            assert.match(rows[0].binding, /^[0-9a-f]{64}$/);
            assert.deepEqual({...rows[0], binding:null}, {name:'Lab', size:2, created:null, reason:null, binding:null});
            assert.equal(readFileSync(marker, 'utf8'), '111111');
            return;
        }
        await wait(250);
    }
    throw Error();
})().catch(() => process.exit(1));
JS
}

launch
holder=$id
check "$holder" holder
launch
peer=$id
check "$peer" peer
sleep 2
check "$peer" busy
docker stop --time 22 "$holder" >/dev/null
test "$(docker wait "$holder")" = 0
check "$peer" restored
check "$peer" "$fault"
test "$(timeout 12 docker wait "$peer")" = 1
echo "PASS — isolated startup and handoff, denied requests, synthetic inventory after real WAHA startup and $fault fault."
