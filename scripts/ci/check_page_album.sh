#!/usr/bin/env bash
# IM-109 (#15). A single Page album against a private in-memory emulator.
set -euo pipefail
umask 077
mode=${1:?Pass fixture or live}
unset provider
case "$mode" in
    fixture)
        network=none
        provider=synthetic
        image=${2:?Local Server image ID required}
        [[ "$image" =~ ^sha256:[0-9a-f]{64}$ ]] || exit 2
        ;;
    live)
        [[ "$GITHUB_REPOSITORY" == niobium-nz/intelliman && "$GITHUB_REF" == refs/heads/main &&
            "$GITHUB_REF_PROTECTED" == true && "$GITHUB_EVENT_NAME" == workflow_dispatch &&
            "$GITHUB_RUN_ATTEMPT" == 1 && "$GITHUB_WORKFLOW_REF" == niobium-nz/intelliman/.github/workflows/page-reader-test.yml@refs/heads/main ]] || exit 2
        network=bridge
        provider=${SCRAPECREATORS_API_KEY:?Missing provider key}
        ;;
    *) exit 2 ;;
esac
unset SCRAPECREATORS_API_KEY
work=$(mktemp -d /dev/shm/intelliman-album.XXXXXXXX)
# Large assemblies are public build outputs. Only keys and private test output need tmpfs.
input=
guest=
storage=
cleanup() {
    local rc=$?
    trap - EXIT
    for id in "$guest" "$storage"; do
        if [[ -n "$id" ]]; then docker rm --force --volumes "$id" >/dev/null || rc=1; fi
    done
    rm -rf -- "$work"
    if [[ -n "$input" ]]; then rm -rf -- "$input"; fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP
input=$(mktemp -d "$RUNNER_TEMP/album.XXXXXXXX")
azurite=mcr.microsoft.com/azure-storage/azurite@sha256:f9791d0a0613e93057c06ae31f7ac0c0222f0530590e67e020b0986c66a36fa6
if [[ "$mode" == live ]]; then
    image=$(jq -er '.image | select(test("^docker[.]io/niobiumnz/intelliman@sha256:[0-9a-f]{64}$"))' scripts/ci/direct-release.json)
    # The preceding offline step pulled and tested the immutable image.
    test "$(docker image inspect "$image" --format '{{.Id}}')" = "$(jq -er .image_id scripts/ci/direct-release.json)"
fi
cp -R tests/Intelliman.Server.Tests/bin/Release/net10.0 "$input/linux"
cp Intelliman.slnx scripts/direct/local/album-guest.sh "$input/"
touch "$input/azurite-key" "$input/server.crt"
manifest="$input/linux/MvcTestingAppManifest.json"
jq 'map_values("/lab/src/" + (split("/") | last))' "$manifest" > "$input/manifest"
mv "$input/manifest" "$manifest"

mkdir "$work/ssl"
cp scripts/direct/local/{probe.cjs,storage.sh} "$work/ssl/"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -keyout "$work/ssl/server.key" -out "$work/ssl/server.crt" \
    -subj '/CN=devstoreaccount1.blob.localhost' -addext 'basicConstraints=critical,CA:FALSE' \
    -addext 'subjectAltName=DNS:devstoreaccount1.blob.localhost,DNS:devstoreaccount1.table.localhost' 2>/dev/null
openssl rand -base64 32 | tr -d '\n' > "$work/ssl/azurite-key"
common=(--platform linux/amd64 --pull never --security-opt no-new-privileges --user 0 --entrypoint /bin/sh --log-driver none)
storage=$(docker create "${common[@]}" --network "$network" --volume "$work/ssl:/ssl:ro" \
    "$azurite" /ssl/storage.sh 127.0.0.1)
docker start "$storage" >/dev/null
for attempt in {1..30}; do
    if docker exec "$storage" node /ssl/probe.cjs >/dev/null 2>&1; then break; fi
    (( attempt < 30 )) || exit 1
    sleep 1
done

# Only this container can receive the provider credential, once via stdin.
# No host credentials, destination, queue component or WhatsApp runtime.
guest=$(docker create "${common[@]}" --interactive --network "container:$storage" --tmpfs /tmp:rw,nosuid,size=384m \
    --env GITHUB_REPOSITORY --env GITHUB_REF --env GITHUB_REF_PROTECTED --env GITHUB_EVENT_NAME \
    --env GITHUB_RUN_ATTEMPT --env GITHUB_WORKFLOW_REF --env INTELLIMAN_ALBUM_MODE="$mode" \
    --env EMULATOR=127.0.0.1 --volume "$input:/input:ro" \
    --volume "$work/ssl/azurite-key:/input/azurite-key:ro" --volume "$work/ssl/server.crt:/input/server.crt:ro" \
    "$image" /input/album-guest.sh)
if ! printf '%s' "$provider" | docker start --attach --interactive "$guest" >"$work/result" 2>/dev/null; then
    echo 'Album verification did not complete.'
    grep -Ex 'Stage (storage|scan|transfer|readback|dispatch|routing-storage (isolation|table-create|role-seed|hosted-mapped-endpoints|reader-groups|unknown-reader|preview|preview-bytes|preview-readback|save|save-receipt|duplicate-save|prepare|prepare-receipt|independent-table-read|reopened-host|final-readback|planner-handoff|unknown))' "$work/result" || true
    grep -Ex 'Routing HTTP status [1-5][0-9]{2} expected [1-5][0-9]{2}' "$work/result" || true
    exit 1
fi
unset provider
test "$(docker wait "$guest")" = 0
test "$(wc -c < "$work/result")" -le 17408
mapfile -t lines < "$work/result"
if [[ "$mode" == fixture ]]; then
    test "${#lines[@]}" = 3
    test "${lines[1]}" = 'PASS hosted routing Table SDK: two roles, Page and WhatsApp, direct and queue, one immutable draft/revision, independent reopen, zero runtime operations.'
else
    test "${#lines[@]}" = 1
fi
receipt="${lines[0]}"
pattern="^PASS $mode batches=[1-8] photos=([2-9]|1[0-2]) blobs=([2-9]|1[0-2]) simulatedRequests=([2-9]|1[0-2]) caption=[01]$"
[[ "$receipt" =~ $pattern ]] || exit 1
(( BASH_REMATCH[2] <= BASH_REMATCH[1] && BASH_REMATCH[3] == BASH_REMATCH[1] )) || exit 1
printf '%s\n' "$receipt"
if [[ "$mode" == fixture ]]; then
    printf '%s\n' "${lines[1]}"
    # Real SDK fixture bytes go only to a bounded offline reader via stdin.
    # Neither private projections nor any row data are printed or retained.
    printf '%s\n' "${lines[2]}" | python3 -B -E -s scripts/ci/verify_routing_storage_handoff.py
fi
