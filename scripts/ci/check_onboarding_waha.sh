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
wrapper=$PWD/src/Intelliman.AppHost/onboarding-waha-start.sh
start() {
    container=$(docker run --detach --pull=never --network none \
        --entrypoint /bin/sh \
        --mount "type=volume,source=$volume,target=/mnt/onboarding" \
        --mount "type=bind,source=$wrapper,target=/tmp/intelliman-onboarding-waha-start.sh,readonly" \
        --mount "type=bind,source=$script,target=/tmp/intelliman-onboarding-fixture.cjs,readonly" \
        -e "WAHA_API_KEY=$key" -e WHATSAPP_DEFAULT_ENGINE=NOWEB -e WHATSAPP_API_PORT=3108 \
        -e WAHA_PRINT_QR=False -e WHATSAPP_SWAGGER_ENABLED=False -e WAHA_DASHBOARD_ENABLED=False \
        "$image" -c '
            fs=$(awk '"'"'$5 == "/mnt/onboarding" { for (i = 7; i < NF; i++) if ($i == "-") { print $(i+1); exit } }'"'"' /proc/self/mountinfo)
            test "$fs" != cifs
            exec /bin/sh /tmp/intelliman-onboarding-waha-start.sh "$fs"
        ')
    test "$(docker inspect "$container" --format '{{.HostConfig.NetworkMode}}')" = none
}
start
if docker exec "$container" /bin/sh /tmp/intelliman-onboarding-waha-start.sh cifs; then
    echo 'Missing expected authentication mount was not refused' >&2; exit 1
fi
docker exec "$container" node /tmp/intelliman-onboarding-fixture.cjs fresh
docker stop --time 15 "$container" >/dev/null
docker rm "$container" >/dev/null
container=''
start
docker exec "$container" node /tmp/intelliman-onboarding-fixture.cjs restored
docker stop --time 15 "$container" >/dev/null
# Separately exercise the actual catalog operator's shared ownership path, not
# the earlier unguarded TEST wrapper. No account or external network is available.
docker rm "$container" >/dev/null
container=''
docker volume rm "$volume" >/dev/null
volume=$(docker volume create --label org.niobium.fixture=im171 "$scope-catalog")
start_catalog() {
    container=$(docker run --detach --pull=never --network none \
        --entrypoint /bin/sh \
        --mount "type=volume,source=$volume,target=/mnt/onboarding" \
        --mount "type=bind,source=$PWD/scripts/direct/catalog-claim.cjs,target=/tmp/catalog-claim.cjs,readonly" \
        --mount "type=bind,source=$PWD/scripts/direct/catalog-operator-runtime.cjs,target=/tmp/catalog-operator-runtime.cjs,readonly" \
        --mount "type=bind,source=$PWD/scripts/direct/catalog-pause-observer.cjs,target=/tmp/catalog-pause-observer.cjs,readonly" \
        --mount "type=bind,source=$script,target=/tmp/intelliman-onboarding-fixture.cjs,readonly" \
        -e "WAHA_API_KEY=$key" -e WHATSAPP_DEFAULT_ENGINE=NOWEB -e WHATSAPP_API_PORT=3108 \
        -e IM171_CATALOG_OWNER=1 -e INTELLIMAN_CATALOG_PAUSE_TRACE=TEST-PAUSE -e WAHA_PRINT_QR=False -e WHATSAPP_SWAGGER_ENABLED=False -e WAHA_DASHBOARD_ENABLED=False \
        "$image" -c '
            fs=$(awk '"'"'$5 == "/mnt/onboarding" { for (i = 7; i < NF; i++) if ($i == "-") { print $(i+1); exit } }'"'"' /proc/self/mountinfo)
            test "$fs" != cifs
            exec node -e "require('"'"'/tmp/catalog-operator-runtime.cjs'"'"').main(process.argv[1])" "$fs"
        ')
    test "$(docker inspect "$container" --format '{{.HostConfig.NetworkMode}}')" = none
}
start_catalog
docker exec "$container" node /tmp/intelliman-onboarding-fixture.cjs fresh
docker logs "$container" 2>&1 | grep -F 'IM-CATALOG-PAUSE stage=manager-stop-enter elapsedMs=' >/dev/null
docker logs "$container" 2>&1 | grep -F 'IM-CATALOG-PAUSE stage=manager-stop-return elapsedMs=' >/dev/null
printf '%s\n' 'Pinned offline provider emitted both allowlisted manager stop phases; no raw vendor log.'
docker stop --time 60 "$container" >/dev/null
test "$(docker inspect "$container" --format '{{.State.ExitCode}}')" = 0
docker rm "$container" >/dev/null
container=''
start_catalog
docker exec "$container" node /tmp/intelliman-onboarding-fixture.cjs restored
docker stop --time 60 "$container" >/dev/null
test "$(docker inspect "$container" --format '{{.State.ExitCode}}')" = 0
printf '%s\n' 'Exclusive catalog operator claim released and restored two stopped fictional slots across recreation.'
printf '%s\n' 'Pinned offline WAHA validated: local SQLite metadata, two distinct durable slots, one network-disabled no-account start/stop, and wrong mount refused. No QR or account.'
