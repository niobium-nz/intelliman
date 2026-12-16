#!/usr/bin/env bash
# IM-103 #9. Fresh Redis on loopback. No Cloud, WhatsApp, stored profile or external network.
set -euo pipefail
app=$(realpath "${1:?Pass the clean Server publish directory}")
daprd=$(realpath "${2:?Pass the Dapr 1.19.3 Linux AMD64 stablecomponents binary}")
node=$(realpath "${3:?Pass the Node 24 Linux AMD64 binary}")
lab=$(realpath "$(dirname "$0")/startup-local.mjs")
runtime=mcr.microsoft.com/dotnet/aspnet@sha256:de062816ad71665f1ae3704818c92a0cdd49278c5764658f669ec04e3e3202fc
redis=redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
test -f "$app/Intelliman.Server.dll"
test "$(sha256sum < "$daprd" | cut -d' ' -f1)" = a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35
run=$(cat /proc/sys/kernel/random/uuid)
common=(--rm --pull=never --read-only --tmpfs "/tmp:rw,nosuid,nodev,mode=1777" --cap-drop ALL --security-opt no-new-privileges)
work=$(mktemp -d)
broker=
active=
# shellcheck disable=SC2329 # EXIT trap
cleanup() {
    if [[ -n $active ]]; then docker stop --time 2 "$active" >/dev/null || true; fi
    if [[ -n $broker ]]; then docker stop --time 2 "$broker" >/dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
install -m755 "$daprd" "$work/daprd"
install -m644 "$lab" "$work/lab.mjs"
mkdir "$work/app"
cp -R "$app/." "$work/app/"
chmod -R a+rX "$work/app"
broker=$(docker run "${common[@]}" --network none --detach --user 999:999 --tmpfs /data:rw,noexec,nosuid \
    --entrypoint redis-server "$redis" --bind 127.0.0.1 --save "" --appendonly no)
stage() {
    active=$(docker run "${common[@]}" --network "container:$broker" --detach --user 1654:1654 -w /app \
        --mount "type=bind,source=$work/app,target=/app,readonly" --mount "type=bind,source=$work/daprd,target=/opt/daprd,readonly" \
        --mount "type=bind,source=$node,target=/opt/node,readonly" --mount "type=bind,source=$work/lab.mjs,target=/opt/lab.mjs,readonly" \
        -e HOME=/tmp -e DAPR_HOST_IP=127.0.0.1 --entrypoint /opt/node "$runtime" /opt/lab.mjs "$run" "$1")
    docker logs -f "$active" &
    local logs=$!
    local code
    code=$(timeout 95 docker wait "$active")
    wait "$logs"
    test "$code" = 0
    active=
}
stage probe
test "$(docker exec "$broker" redis-cli XLEN dispatchpostcommand)" = 1
test "$(docker exec "$broker" redis-cli --json XINFO GROUPS dispatchpostcommand)" = '[]'
echo "PASS one Direct event waiting with no subscriber and publisher stopped"
stage dispatcher
docker exec "$broker" redis-cli --json XINFO GROUPS dispatchpostcommand | jq -e \
    'length == 1 and .[0].name == "intelliman-dispatcher-test" and .[0].pending == 0 and .[0].lag == 0' >/dev/null
test "$(docker exec "$broker" redis-cli XLEN preprocesspostcommand)" = 0
echo "PASS Direct event acknowledged with no lag or pending entry. No preprocessing input."
