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

source scripts/direct/local/prepare.sh
stage='cached images'
image=$(jq -er '.image | select(test("^docker[.]io/niobiumnz/intelliman@sha256:[0-9a-f]{64}$"))' scripts/ci/direct-release.json)
waha=docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf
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

# Extract only the Node executable and Redis tools. Neither default entrypoint runs.
stage='isolated tools'
extract() {
    container run --rm --network none --platform linux/amd64 --rosetta --entrypoint /bin/sh \
        --user 0 --volume "$work/tools:/out" "$1" -ec "$2" > "$work/extract.log" 2>&1
}
mkdir "$work/tools"
extract "$waha" 'cp "$(command -v node)" /out/node'
mv "$work/tools/node" "$input/node"
check_relay_node
extract "$redis" "$redis_tools"
mv "$work/tools/"* "$input/redis/"

stage='private storage'
id="im112-$(openssl rand -hex 12)"
container network create --internal "$id-net" >/dev/null
net="$id-net"
container create --platform linux/arm64 --name "$id" --network "$net" --no-dns --volume "$ssl:/ssl:ro" \
    --entrypoint /bin/sh "$azurite" /ssl/storage.sh 0.0.0.0 > "$work/storage.log" 2>&1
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
    if container exec "$id" node /ssl/probe.cjs >/dev/null 2>&1; then break; fi
    (( attempt < 30 )) || exit 1
    sleep 1
done

stage='isolated Direct rehearsal'
# Copy the image's assemblies over the test build, then drop privileges before any tests.
container run --rm --platform linux/amd64 --rosetta --network "$net" --no-dns --name "$id-check" \
    --memory 4G -e EMULATOR="$ip" --volume "$ssl:/ssl:ro" --volume "$input:/input:ro" \
    --entrypoint /bin/sh --user 0 "$image" /input/guest.sh > "$work/result" 2>&1 && result=0 || result=$?
report_relay "$result"
