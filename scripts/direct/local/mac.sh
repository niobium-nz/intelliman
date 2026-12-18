#!/usr/bin/env bash
# IM-112 (#18). Apple Container rehearsal. The runtime has no route to external services.
set -euo pipefail
umask 077
[[ $(uname -sm) == 'Darwin arm64' ]] || { echo 'Requires Apple Silicon.' >&2; exit 2; }
binary=$(realpath "${1:?Pass the Linux amd64 Dapr 1.19.3 stablecomponents binary}")
cd "$(git rev-parse --show-toplevel)"
mkdir -p artifacts
work=$(mktemp -d "$PWD/artifacts/relay.XXXXXXXX")
stage=inputs
net=
id=
cleanup() {
    local rc=$?
    trap - EXIT
    if [[ -n $net ]]; then
        container stop "$id-check" >/dev/null 2>&1 || true
        container delete "$id-check" >/dev/null 2>&1 || true
        container stop "$id" >/dev/null 2>&1 || true
        container delete "$id" >/dev/null 2>&1 || true
        if ! container network delete "$net" >/dev/null 2>&1; then
            echo "Check cleanup of $net." >&2
            rc=1
        fi
    fi
    rm -rf -- "$work"
    if (( rc )); then echo "Local relay failed at $stage." >&2; fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP

input="$work/input"
ssl="$work/ssl"
mkdir -p "$input/redis" "$input/src/Intelliman.Server" "$ssl"
install -m 755 "$binary" "$input/daprd"
[[ $(shasum -a 256 < "$input/daprd" | cut -d' ' -f1) == a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35 ]] || exit 2
image=$(jq -er '.image | select(test("^docker[.]io/niobiumnz/intelliman@sha256:[0-9a-f]{64}$"))' scripts/ci/direct-release.json)
waha=docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf
redis=docker.io/library/redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
azurite=mcr.microsoft.com/azure-storage/azurite:3.37.0
azurite_id=830430c1da1a2d537e08f3e6764dd1f5ae00cf0346bcaf625b968ec3f0971fd5
# Apple Container can wrap a single-platform manifest in a local OCI index.
container image list --format json > "$work/images.json"
for ref in "$image" "$waha" "$redis"; do
    jq -e --arg ref "$ref" --arg digest "${ref#*@}" '
        any(.[]; .configuration.name == $ref and (.id == ($digest | split(":")[1]) or
            any(.variants[]; .digest == $digest and .platform.architecture == "amd64")))' \
        "$work/images.json" >/dev/null
done
jq -e --arg ref "$azurite" --arg id "$azurite_id" 'any(.[]; .configuration.name == $ref and
    .id == $id)' \
    "$work/images.json" >/dev/null

stage='test assembly build'
project=tests/Intelliman.Server.Tests
dotnet restore "$project" --locked-mode --artifacts-path "$work/build" -m:1 > "$work/restore.log" 2>&1
dotnet build "$project" --no-restore -c Release --artifacts-path "$work/build" \
    -p:DirectRelayLab=true -m:1 > "$work/build.log" 2>&1
mv "$work/build/bin/Intelliman.Server.Tests/release" "$input/linux"
cp Intelliman.slnx scripts/direct/local/relay.cjs "$input/"
mkdir "$input/direct" "$input/poc"
cp scripts/direct/guard.cjs "$input/direct/"
cp scripts/poc/sender-version.cjs "$input/poc/"
manifest="$input/linux/MvcTestingAppManifest.json"
jq 'map_values("/lab/src/" + (split("/") | last))' "$manifest" > "$work/manifest"
mv "$work/manifest" "$manifest"

# Extract only the Node executable and Redis tools. Neither default entrypoint runs.
stage='isolated tools'
extract() {
    container run --rm --network none --platform linux/amd64 --rosetta --entrypoint /bin/sh \
        --user 0 --volume "$work/tools:/out" "$1" -ec "$2" > "$work/extract.log" 2>&1
}
mkdir "$work/tools"
extract "$waha" 'cp "$(command -v node)" /out/node'
mv "$work/tools/node" "$input/node"
extract "$redis" 'cp -L /lib/ld-musl-x86_64.so.1 /usr/lib/libssl.so.3 /usr/lib/libcrypto.so.3 /usr/local/bin/redis-server /usr/local/bin/redis-cli /out/'
mv "$work/tools/"* "$input/redis/"

stage='private storage'
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -keyout "$ssl/server.key" -out "$ssl/server.crt" \
    -subj '/CN=devstoreaccount1.blob.localhost' \
    -addext 'subjectAltName=DNS:devstoreaccount1.blob.localhost,DNS:devstoreaccount1.table.localhost' 2>/dev/null
openssl rand -base64 32 | tr -d '\n' > "$ssl/azurite-key"
id="im112-$(openssl rand -hex 12)"
container network create --internal "$id-net" >/dev/null
net="$id-net"
container create --platform linux/arm64 --name "$id" --network "$net" --no-dns --volume "$ssl:/ssl:ro" \
    --entrypoint /bin/sh "$azurite" -ec '
export AZURITE_ACCOUNTS="devstoreaccount1:$(cat /ssl/azurite-key)"
exec azurite -l /data --blobHost 0.0.0.0 --blobPort 10443 --tableHost 0.0.0.0 --tablePort 10445 \
    --cert /ssl/server.crt --key /ssl/server.key --silent --skipApiVersionCheck' > "$work/storage.log" 2>&1
# The local tag can change during the build. Check what the stopped guest actually resolved.
container inspect "$id" | jq -e --arg id "$id" --arg digest "sha256:$azurite_id" '
    length == 1 and (.[0] | .id == $id and .status.state == "stopped" and
        .configuration.image.descriptor.digest == $digest and
        .configuration.platform.os == "linux" and .configuration.platform.architecture == "arm64")' >/dev/null
container start "$id" >> "$work/storage.log" 2>&1
ip=$(container exec "$id" hostname -i | python3 -I -B -c '
import sys, ipaddress
v = ipaddress.ip_interface(sys.stdin.read().split()[0]).ip
if v.version != 4 or not v.is_private: sys.exit(1)
print(v)')
for attempt in {1..30}; do
    if container exec "$id" node -e '
        const tls = require("node:tls");
        for (const port of [10443,10445]) {
            const socket = tls.connect({host:"127.0.0.1", port, servername:"devstoreaccount1.blob.localhost",
                ca:require("node:fs").readFileSync("/ssl/server.crt")}, () => socket.end());
            socket.setTimeout(1000, () => process.exit(1));
        }' >/dev/null 2>&1; then break; fi
    (( attempt < 30 )) || exit 1
    sleep 1
done

stage='isolated Direct rehearsal'
# Copy the image's assemblies over the test build, then drop privileges before any tests.
container run --rm --platform linux/amd64 --rosetta --network "$net" --no-dns --name "$id-check" \
    --memory 4G -e EMULATOR="$ip" --volume "$ssl:/ssl:ro" --volume "$input:/input:ro" \
    --entrypoint /bin/sh --user 0 "$image" -ec '
echo "$EMULATOR devstoreaccount1.blob.localhost devstoreaccount1.table.localhost" >> /etc/hosts
cp /ssl/azurite-key /ssl/server.crt /run/
mkdir /lab
cp -R /input/. /lab/
cp /app/appsettings.json /lab/src/Intelliman.Server/
cp -f /app/*.dll /app/Intelliman.Server.deps.json /app/Intelliman.Server.runtimeconfig.json /lab/linux/
for name in Intelliman.Contracts Intelliman.Core Intelliman.Server; do cmp /app/$name.dll /lab/linux/$name.dll; done
chmod -R a+rX /lab
chmod 755 /lab/node /lab/daprd /lab/redis/*
chown 1654:1654 /run/azurite-key /run/server.crt
cd /tmp
exec setpriv --reuid 1654 --regid 1654 --clear-groups /lab/node /lab/relay.cjs' > "$work/result" 2>&1 || {
    grep -E '^FAIL [a-zA-Z ]+$' "$work/result" >&2 || true
    exit 1
}
grep '^PASS ' "$work/result"
