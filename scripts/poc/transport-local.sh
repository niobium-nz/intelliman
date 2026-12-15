#!/usr/bin/env bash
# IM-103 F06. Exercise two real Dapr HTTP callbacks with a disposable, isolated Redis transport.
set -euo pipefail
image=${1:?Pass the local Server image ID}
binary=${2:?Pass the path to daprd 1.19.3 stablecomponents for Linux AMD64}
redis='redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe'
docker image inspect "$image" | jq -e '.[0] | .Os == "linux" and .Architecture == "amd64" and (.Config.User | test("^[1-9][0-9]*$"))' >/dev/null
run=$(cat /proc/sys/kernel/random/uuid)
work=$(mktemp -d)
containers=()
# shellcheck disable=SC2329 # Runs via the EXIT trap.
cleanup() {
    if (( ${#containers[@]} )); then
        docker stop --time 3 "${containers[@]}" >/dev/null || true
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
install -m755 "$binary" "$work/daprd"
echo "a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35  $work/daprd" | sha256sum --check
mkdir -m755 "$work/components"
common=(--detach --rm --pull=never --read-only --tmpfs "/tmp:rw,noexec,nosuid" --cap-drop=ALL --security-opt no-new-privileges)
broker=$(docker run "${common[@]}" --network none --user 999:999 --tmpfs /data:rw,noexec,nosuid \
    --entrypoint redis-server "$redis" --bind 127.0.0.1 --save "" --appendonly no)
containers+=("$broker")
for role in dispatcher preprocessor; do
    cat > "$work/components/$role.yaml" <<YAML
apiVersion: dapr.io/v1alpha1
kind: Component
metadata:
  name: intelliman-$role-test-bus
spec:
  type: pubsub.redis
  version: v1
  metadata:
  - name: redisHost
    value: "127.0.0.1:6379"
scopes:
- intelliman-$role-test
YAML
    chmod 644 "$work/components/$role.yaml"
done

# The two apps and sidecars share only this disposable loopback network with Redis.
start_role() {
    local role=$1 port=$2 http=$3 grpc=$4 queue=$5 app container
    app=intelliman-${role,,}-test
    container=$(docker run "${common[@]}" --network "container:$broker" \
        --mount type=bind,source="$work/daprd",target=/opt/daprd,readonly \
        --mount type=bind,source="$work/components",target=/opt/components,readonly \
        -e "ASPNETCORE_HTTP_PORTS=$port" -e "DAPR_HTTP_PORT=$http" \
        -e Intelliman__Environment=TEST -e "Intelliman__Role=$role" -e "Intelliman__TransportProbeRunId=$run" "$image")
    containers+=("$container")
    docker exec -e DAPR_HOST_IP=127.0.0.1 "$container" /opt/daprd --app-id "$app" --app-port "$port" \
        --dapr-http-port "$http" --dapr-grpc-port "$grpc" --resources-path /opt/components \
        --dapr-listen-addresses 127.0.0.1 --enable-metrics=false > "$work/$role.log" 2>&1 &
    for _ in {1..30}; do
        if docker exec "$container" bash -ec '
            exec 3<>/dev/tcp/127.0.0.1/"$1"
            printf "GET /v1.0/metadata HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n" >&3
            cat <&3' check "$http" 2>/dev/null | tr -d '\r' | sed '1,/^$/d' | \
            jq -e --arg app "$app" --arg queue "$queue" '
                .id == $app and (.components | length) == 1 and .components[0].name == ($app + "-bus")
                and (.subscriptions | length) == 1 and .subscriptions[0].topic == $queue' >/dev/null; then
            echo "PASS $role subscribed to $queue"
            return
        fi
        sleep 1
    done
    echo "$role subscription did not become ready" >&2
    tail -10 "$work/$role.log" >&2
    return 1
}

start_role Dispatcher 8080 3500 50001 dispatchpostcommand
start_role Preprocessor 8081 3501 50002 preprocesspostcommand
payload=$(jq -nc --arg id "$run" '{
    dispatch: {schemaVersion:1, jobId:$id, routeId:"test-only", configurationVersion:"poc-v1",
               post:{sourceId:"synthetic", providerPostId:($id|gsub("-"; "")), text:"F06 pass-through"},
               destinations:[{destinationId:"no-send"}]},
    profileVersion:"pass-through-v1"
}')
# Observe the two Dapr-generated CloudEvents and the real consumer group receipts.
check_stream() {
    local queue=$1 consumer=$2
    docker exec "$broker" redis-cli --json XRANGE "$queue" - + | jq -e --arg topic "$queue" --arg id "$run" '
        length == 1 and (.[0][1] as $fields |
            [range(0; $fields | length; 2) | select($fields[.] == "data") | $fields[. + 1]] |
            length == 1 and (.[0] | fromjson |
            .specversion == "1.0" and .topic == $topic
            and .source == "intelliman-preprocessor-test" and .pubsubname == "intelliman-preprocessor-test-bus"
            and (.id | length) > 0 and .id != $id and (.data.dispatch.jobId // .data.jobId) == $id))' >/dev/null || return 1
    docker exec "$broker" redis-cli --json XINFO GROUPS "$queue" | jq -e --arg group "$consumer" '
        length == 1 and .[0].name == $group and .[0].pending == 0 and .[0].lag == 0' >/dev/null
}

# Submit once to Dapr. No Edge process or direct callback.
docker exec "${containers[2]}" bash -ec '
    exec 3<>/dev/tcp/127.0.0.1/3501
    printf "POST /v1.0/publish/intelliman-preprocessor-test-bus/preprocesspostcommand HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: %s\r\nConnection: close\r\n\r\n%s" "${#1}" "$1" >&3
    cat <&3' publish "$payload" | grep '^HTTP/1\.[01] 204 '
for _ in {1..30}; do
    if docker logs "${containers[1]}" 2>&1 | grep -F "F06 transport probe $run accepted by Dispatcher" >/dev/null &&
        docker logs "${containers[2]}" 2>&1 | grep -F "F06 transport probe $run accepted by Preprocessor" >/dev/null &&
        check_stream preprocesspostcommand intelliman-preprocessor-test &&
        check_stream dispatchpostcommand intelliman-dispatcher-test; then
        echo "PASS run $run accepted by Preprocessor and Dispatcher, one CloudEvent per stream with no pending entries."
        echo "PASS synthetic F06 handoff with Edge absent. No Azure or WhatsApp connection."
        exit 0
    fi
    sleep 1
done
echo "Missing or unexpected CloudEvent or consumer receipt" >&2
exit 1
