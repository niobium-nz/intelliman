#!/usr/bin/env bash
# IM-111 (#17), IM-112 (#18). Check the same local image before handing it to the next job.
set -euo pipefail
umask 077
image=${1:?Pass the local Server image ID}
[[ $(uname -sm) == 'Linux x86_64' && "$image" =~ ^sha256:[0-9a-f]{64}$ ]]
docker image inspect "$image" | jq -e --arg id "$image" '
    length == 1 and (.[0] | .Id == $id and .Os == "linux" and
        .Architecture == "amd64" and .Config.User == "1654")' >/dev/null

work=$(mktemp -d "${RUNNER_TEMP:-/tmp}/relay.XXXXXXXX")
stage='pinned binaries'
storage=
guest=
cleanup() {
    local rc=$?
    trap - EXIT
    for id in "$guest" "$storage"; do
        if [[ -n "$id" ]]; then docker rm --force --volumes "$id" >/dev/null || rc=1; fi
    done
    rm -rf -- "$work"
    if (( rc )); then echo "Linux relay failed at $stage." >&2; fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP

# Fetch the Node build used by the pinned supervisor without pulling the entire WAHA image.
curl -fsSL --retry 3 -o "$work/node.tar.xz" \
    https://nodejs.org/dist/v24.22.3/node-v24.22.3-linux-x64.tar.xz
echo "4f2b175a6d53a5c617a80dba2676238a0688cef28c6da4eba35c7d844e66fcfb  $work/node.tar.xz" | sha256sum --check --status
curl -fsSL --retry 3 -o "$work/daprd.tar.gz" \
    https://github.com/dapr/dapr/releases/download/v1.19.3/daprd_linux_amd64-stablecomponents.tar.gz
echo "9ed36fcfae7af236d8a1a2903f53008cf88f50781669d72877882478e1feceb6  $work/daprd.tar.gz" | sha256sum --check --status
tar -xzf "$work/daprd.tar.gz" -C "$work" daprd
binary="$work/daprd"
source scripts/direct/local/prepare.sh
stage='isolated tools'
tar -xOJf "$work/node.tar.xz" node-v24.22.3-linux-x64/bin/node > "$input/node"
check_relay_node

if [[ ${CHECK_STORAGE_JOB:-} == true ]]; then
    stage='isolated TEST storage job'
    bash scripts/ci/check_storage_job.sh "$work/storage-job" "$image" "$input/node"
fi

# Azurite 3.37.0 linux/amd64. The emulator has no network interfaces except loopback.
azurite=mcr.microsoft.com/azure-storage/azurite@sha256:f9791d0a0613e93057c06ae31f7ac0c0222f0530590e67e020b0986c66a36fa6
for ref in "$redis" "$azurite"; do
    docker pull --quiet --platform linux/amd64 "$ref" >/dev/null
done
isolated=(--platform linux/amd64 --pull never --security-opt no-new-privileges --entrypoint /bin/sh --user 0)
docker run --rm "${isolated[@]}" --network none --volume "$input/redis:/out" "$redis" -ec "$redis_tools"

if [[ ${CHECK_STORAGE_JOB:-} == true ]]; then
    stage='isolated Page album'
    bash scripts/ci/check_page_album.sh fixture "$image"
fi

stage='private storage'
storage=$(docker create "${isolated[@]}" --network none --volume "$ssl:/ssl:ro" \
    "$azurite" /ssl/storage.sh 127.0.0.1)
docker start "$storage" >/dev/null
for attempt in {1..30}; do
    if docker exec "$storage" node /ssl/probe.cjs >/dev/null 2>&1; then break; fi
    (( attempt < 30 )) || exit 1
    sleep 1
done

stage='isolated Direct rehearsal'
# Join only the emulator's network namespace. No bridge, published ports or host credentials.
guest=$(docker create "${isolated[@]}" --network "container:$storage" --env EMULATOR=127.0.0.1 \
    --volume "$ssl:/ssl:ro" --volume "$input:/input:ro" "$image" /input/guest.sh)
docker start --attach "$guest" > "$work/result" 2>&1 && result=0 || result=$?
if [[ $result == 0 ]]; then result=$(docker wait "$guest"); fi
report_relay "$result"
echo "PASS isolated Direct relay on $image"
