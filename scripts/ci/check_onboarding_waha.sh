#!/usr/bin/env bash
# Offline #171 vendor contract check. No account credential, provider network or send.
set -euo pipefail
image='docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf'
test "$(grep -Fxc "WAHA = \"$image\"" scripts/direct/edge/stage_edge.py)" = 1
docker pull "$image" >/dev/null
test "$(docker image inspect "$image" --format '{{.Id}} {{.Architecture}}')" = 'sha256:1cc6e7c1937ff11eb3358d9eccfdabe25eacad4952117f16937bb21536a700a1 amd64'
scope="im171-check-$(openssl rand -hex 8)"
volume=''
container=''
cleanup() {
    if [[ -n "$container" ]]; then docker rm -f "$container" >/dev/null 2>&1 || true; fi
    if [[ -n "$volume" ]]; then docker volume rm "$volume" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT
volume=$(docker volume create --label org.niobium.fixture=im171 "$scope")
key=$(openssl rand -hex 32)
script=$PWD/scripts/ci/onboarding-waha-fixture.cjs
start() {
    container=$(docker run --detach --pull=never --network none \
        --mount "type=volume,source=$volume,target=/app/.sessions" \
        --mount "type=bind,source=$script,target=/tmp/intelliman-onboarding-fixture.cjs,readonly" \
        -e "WAHA_API_KEY=$key" -e WHATSAPP_DEFAULT_ENGINE=NOWEB -e WHATSAPP_API_PORT=3108 \
        -e WAHA_PRINT_QR=False -e WHATSAPP_SWAGGER_ENABLED=False -e WAHA_DASHBOARD_ENABLED=False \
        -e WHATSAPP_RESTART_ALL_SESSIONS=False "$image")
    test "$(docker inspect "$container" --format '{{.HostConfig.NetworkMode}}')" = none
}
start
docker exec "$container" node /tmp/intelliman-onboarding-fixture.cjs fresh
docker stop --time 15 "$container" >/dev/null
docker rm "$container" >/dev/null
container=''
start
docker exec "$container" node /tmp/intelliman-onboarding-fixture.cjs restored
docker stop --time 15 "$container" >/dev/null
printf '%s\n' 'Pinned offline WAHA validated: two distinct unstarted slots persisted across container recreation. No QR or account.'
