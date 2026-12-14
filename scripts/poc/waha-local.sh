#!/usr/bin/env bash
# IM-102 (#8). Local, unpaired NOWEB experiment only. Never attach a real session.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
server=src/Intelliman.Server/bin/Release/net10.0/Intelliman.Server.dll
test -f "$server" || { echo "Build Release first." >&2; exit 1; }
image=devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf
# Also allow an explicitly identified local import on space-limited Docker VFS hosts.
if [[ -n ${WAHA_POC_LOCAL_IMAGE_ID:-} ]]; then
    [[ $WAHA_POC_LOCAL_IMAGE_ID =~ ^sha256:[0-9a-f]{64}$ ]] || exit 2
    image=$WAHA_POC_LOCAL_IMAGE_ID
fi
printf 'WAHA image %s\n' "$image"
docker version --format 'Docker server {{.Server.Version}}'
volume=$(docker volume create)
containers=()
server_pid=
log=$(mktemp)
cleanup() {
    if [[ -n $server_pid ]]; then kill "$server_pid" 2>/dev/null || true; fi
    for id in "${containers[@]}"; do docker container rm -f "$id" >/dev/null || true; done
    docker volume rm "$volume" >/dev/null
    unlink "$log"
}
trap cleanup EXIT
trap 'exit 1' INT TERM

create_replica() {
    local id
    id=$(WAHA_API_KEY="$(openssl rand -hex 32)" docker create --network none --log-driver none \
        --mount "type=volume,source=$volume,target=/app/.sessions/noweb,volume-nocopy" \
        --env WAHA_API_KEY --env WHATSAPP_DEFAULT_ENGINE=NOWEB \
        --env WAHA_LOCAL_STORE_BASE_DIR=/app/.sessions --env WAHA_NAMESPACE=metadata \
        --env WAHA_WORKER_RESTART_SESSIONS=False --env WHATSAPP_RESTART_ALL_SESSIONS=False \
        --env WAHA_PRINT_QR=False --env WAHA_DASHBOARD_ENABLED=False \
        --env WHATSAPP_SWAGGER_ENABLED=False --entrypoint /usr/bin/tini "$image" \
        -- flock --no-fork --nonblock --conflict-exit-code 73 /app/.sessions/noweb/.owner /entrypoint.sh)
    containers+=("$id")
}

check_replica() {
    docker exec -i "$1" node --input-type=module - "$2" < scripts/poc/waha-session.mjs
}

expect_contention() {
    docker start "$replacement" >/dev/null
    local status
    status=$(timeout 15 docker wait "$replacement")
    [[ $status == 73 ]] || { echo "Expected lock contention, got $status" >&2; exit 1; }
}

create_replica
owner=${containers[0]}
docker start "$owner" >/dev/null
check_replica "$owner" create
create_replica
replacement=${containers[1]}
expect_contention
echo "PASS  Replacement could not start a second WAHA runtime."

# Start only the credential-free Dispatcher scaffold. Its HTTP readiness is
# independent of the session. Kill only this child, leaving WAHA alive.
ASPNETCORE_ENVIRONMENT=Development Intelliman__Environment=LOCAL Intelliman__Role=Dispatcher \
    dotnet "$server" --urls http://127.0.0.1:0 >"$log" 2>&1 &
server_pid=$!
for _ in {1..100}; do
    url=$(grep -oE 'Now listening on: http://127.0.0.1:[0-9]+' "$log" | cut -d' ' -f4 || true)
    [[ -n $url ]] && break
    sleep 0.1
done
[[ -n $url ]]
[[ $(curl --noproxy 127.0.0.1 -fsS --max-time 5 "$url/health") == Healthy ]]
curl --noproxy 127.0.0.1 -fsS --max-time 5 "$url/scaffold" | grep -q '"role":"Dispatcher"'
kill -KILL "$server_pid"
wait "$server_pid" 2>/dev/null || true
server_pid=
expect_contention
check_replica "$owner" surviving
echo "PASS  Dispatcher was ready while unpaired. After its crash the live WAHA still excluded the replacement."

docker stop --timeout 15 "$owner" >/dev/null
docker start "$replacement" >/dev/null
check_replica "$replacement" restored
echo "PASS  Fresh WAHA read the updated stopped session with new metadata and no history store."
