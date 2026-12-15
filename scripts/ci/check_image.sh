#!/usr/bin/env bash
# IM-103. Check one local image without exposing ports or contacting providers.
set -euo pipefail
image=${1:?Pass the local Server image reference}
docker image inspect "$image" | jq -e '
  .[0] | .Os == "linux" and .Architecture == "amd64"
  and (.Config.User | test("^[1-9][0-9]*$"))
' >/dev/null

container=
stop_role() {
    if [[ -n "$container" ]]; then
        docker stop --time 5 "$container" >/dev/null
        container=
    fi
}
trap stop_role EXIT

# The SDK's ASP.NET image has Bash. Use loopback inside the network-isolated container.
get_endpoint() {
    docker exec "$container" bash -ec '
        exec 3<>/dev/tcp/127.0.0.1/8080
        printf "GET /%s HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n" "$1" >&3
        cat <&3
    ' check "$1" | tr -d '\r' | awk '
        NR == 1 && $2 != 200 { exit 1 }
        body { print }
        /^$/ { body = 1 }
        END { if (!body) exit 1 }
    '
}

for role in Edge Dispatcher Preprocessor; do
    facebook=false
    if [[ "$role" == Edge ]]; then facebook=true; fi
    container=$(docker run --detach --rm --pull=never --network none --read-only \
        --tmpfs /tmp:rw,noexec,nosuid --cap-drop=ALL --security-opt no-new-privileges \
        --env ASPNETCORE_ENVIRONMENT=Development --env Intelliman__Environment=TEST \
        --env "Intelliman__Role=$role" --env "Intelliman__Watchers__FacebookPage__Enabled=$facebook" \
        --env Intelliman__Watchers__WhatsApp__Enabled=false "$image")
    for attempt in {1..30}; do
        if get_endpoint health >/dev/null 2>&1; then break; fi
        if [[ "$attempt" == 30 ]]; then
            echo "$role did not become healthy" >&2
            exit 1
        fi
        sleep 1
    done
    get_endpoint alive >/dev/null
    get_endpoint scaffold | jq -e --arg role "$role" --argjson facebook "$facebook" '
        .role == $role and .environment == "TEST" and .activeIntegrations == []
        and .configuredWatchers == {whatsApp: false, facebookPage: $facebook}
    ' >/dev/null
    echo "PASS — $role readiness, liveness and isolated configuration"
    stop_role
done
