#!/usr/bin/env bash
# IM-103 F06. Queue a synthetic event before starting either subscriber. Only Redis stays up.
set -euo pipefail
image=${1:?Pass the local Server image ID}
binary=${2:?Pass the path to daprd 1.19.3 stablecomponents for Linux AMD64}
redis='redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe'
docker image inspect "$image" | jq -e '.[0] | .Os == "linux" and .Architecture == "amd64" and (.Config.User | test("^[1-9][0-9]*$"))' >/dev/null
run=$(cat /proc/sys/kernel/random/uuid)
work=$(mktemp -d)
broker=
active=
# shellcheck disable=SC2329 # Runs via the EXIT trap.
cleanup() {
    if [[ -n $active ]]; then docker stop --time 3 "$active" >/dev/null || true; fi
    if [[ -n $broker ]]; then docker stop --time 3 "$broker" >/dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
install -m755 "$binary" "$work/daprd"
echo "a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35  $work/daprd" | sha256sum --check
mkdir -m755 "$work/components"
common=(--detach --rm --pull=never --read-only --tmpfs "/tmp:rw,noexec,nosuid" --cap-drop=ALL --security-opt no-new-privileges)
broker=$(docker run "${common[@]}" --network none --user 999:999 --tmpfs /data:rw,noexec,nosuid \
    --entrypoint redis-server "$redis" --bind 127.0.0.1 --save "" --appendonly no)
common+=(--network "container:$broker" -e DAPR_HOST_IP=127.0.0.1
    --mount "type=bind,source=$work/daprd,target=/opt/daprd,readonly"
    --mount "type=bind,source=$work/components,target=/opt/components,readonly")
dapr=(--resources-path /opt/components --dapr-listen-addresses 127.0.0.1 --enable-metrics=false)
for role in probe preprocessor dispatcher; do
    case "$role" in
        probe) publish=preprocesspostcommand; subscribe= ;;
        preprocessor) publish=dispatchpostcommand; subscribe=preprocesspostcommand ;;
        dispatcher) publish=; subscribe=dispatchpostcommand ;;
    esac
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
  - name: publishingScopes
    value: "intelliman-$role-test=$publish"
  - name: subscriptionScopes
    value: "intelliman-$role-test=$subscribe"
scopes:
- intelliman-$role-test
YAML
    chmod 644 "$work/components/$role.yaml"
done

# One Dapr process at a time. The probe publisher has no application or subscriber.
start_stage() {
    local role=$1 queue=$2 app
    app=intelliman-${role,,}-test
    if [[ $role == Probe ]]; then
        active=$(docker run "${common[@]}" --entrypoint /opt/daprd "$image" --app-id "$app" "${dapr[@]}")
    else
        active=$(docker run "${common[@]}" -e ASPNETCORE_HTTP_PORTS=8080 -e DAPR_HTTP_PORT=3500 \
            -e Intelliman__Environment=TEST -e "Intelliman__Role=$role" -e "Intelliman__TransportProbeRunId=$run" "$image")
        docker exec "$active" /opt/daprd --app-id "$app" --app-port 8080 "${dapr[@]}" > "$work/$role.log" 2>&1 &
    fi
    for _ in {1..30}; do
        if docker exec "$active" bash -ec '
            exec 3<>/dev/tcp/127.0.0.1/3500
            printf "GET /v1.0/metadata HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n" >&3
            cat <&3' 2>/dev/null | tr -d '\r' | sed '1,/^$/d' | \
            jq -e --arg app "$app" --arg queue "$queue" '
                .id == $app and (.components | length) == 1 and .components[0].name == ($app + "-bus")
                and ([.subscriptions[]?.topic] == (if $queue == "" then [] else [$queue] end))' >/dev/null; then
            echo "PASS $role loaded its own component and expected subscriptions"
            return
        fi
        sleep 1
    done
    echo "$role did not become ready" >&2
    if [[ -f $work/$role.log ]]; then tail -10 "$work/$role.log" >&2; fi
    return 1
}

stop_stage() {
    docker stop --time 3 "$active" >/dev/null
    active=
}

payload=$(jq -nc --arg id "$run" '{
    dispatch: {schemaVersion:1, jobId:$id, routeId:"test-only", configurationVersion:"poc-v1",
               post:{sourceId:"synthetic", providerPostId:($id|gsub("-"; "")), text:"F06 pass-through"},
               destinations:[{destinationId:"no-send"}]},
    profileVersion:"pass-through-v1"
}')

# Only the disposable Redis lab receives these negative controls. Fail if Dapr
# permits the wrong process to enqueue, even if a later callback would reject it.
expect_publish() {
    local role=$1 queue=$2 status=$3 body=$4
    docker exec "$active" bash -ec '
        exec 3<>/dev/tcp/127.0.0.1/3500
        printf "POST /v1.0/publish/%s/%s HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: %s\r\nConnection: close\r\n\r\n%s" "$1" "$2" "${#3}" "$3" >&3
        cat <&3' publish "intelliman-${role,,}-test-bus" "$queue" "$body" | grep "^HTTP/1\\.[01] $status " >/dev/null ||
        { echo "Expected HTTP $status for $role publishing to $queue" >&2; return 1; }
    echo "PASS $role publish to $queue returned HTTP $status"
}

# Check each complete event after stopping its publisher, before any subscriber exists.
check_backlog() {
    local queue=$1 source=$2
    docker exec "$broker" redis-cli --json XRANGE "$queue" - + | \
        jq -e --arg topic "$queue" --arg publisher "$source" --argjson payload "$payload" '
        length == 1 and (.[0][1] as $fields |
            [range(0; $fields | length; 2) | select($fields[.] == "data") | $fields[. + 1]] |
            length == 1 and (.[0] | fromjson |
            .specversion == "1.0" and .topic == $topic and .type == "com.dapr.event.sent"
            and .source == $publisher and .pubsubname == ($publisher + "-bus")
            and (.id | length) > 0 and .id != $payload.dispatch.jobId
            and .data == (if $topic == "preprocesspostcommand" then $payload else $payload.dispatch end)))' >/dev/null
    docker exec "$broker" redis-cli --json XINFO GROUPS "$queue" | jq -e 'length == 0' >/dev/null
    echo "PASS one $queue CloudEvent waiting with publisher stopped and no consumer group"
}

consume() {
    local role=$1 queue=$2
    start_stage "$role" "$queue"
    expect_publish "$role" "$queue" 403 '{}'
    if [[ $role == Dispatcher ]]; then expect_publish "$role" preprocesspostcommand 403 '{}'; fi
    for _ in {1..30}; do
        if docker logs "$active" 2>&1 | grep -F "F06 transport probe $run accepted by $role" >/dev/null &&
            docker exec "$broker" redis-cli --json XINFO GROUPS "$queue" | jq -e --arg group "intelliman-${role,,}-test" '
                length == 1 and .[0].name == $group and .[0].pending == 0 and .[0].lag == 0' >/dev/null; then
            stop_stage
            echo "PASS $role accepted run $run with no pending entries or lag, then stopped"
            return
        fi
        sleep 1
    done
    echo "Missing $role receipt or acknowledgement" >&2
    tail -10 "$work/$role.log" >&2
    return 1
}

start_stage Probe ""
expect_publish Probe dispatchpostcommand 403 '{}'
expect_publish Probe preprocesspostcommand 204 "$payload"
stop_stage
check_backlog preprocesspostcommand intelliman-probe-test
consume Preprocessor preprocesspostcommand
check_backlog dispatchpostcommand intelliman-preprocessor-test
consume Dispatcher dispatchpostcommand
for queue in preprocesspostcommand dispatchpostcommand; do
    test "$(docker exec "$broker" redis-cli XLEN "$queue")" = 1
done
echo "PASS synthetic F06 handoff with no overlapping stages, Edge, Azure or WhatsApp connection."
