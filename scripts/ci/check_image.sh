#!/usr/bin/env bash
# IM-103 and IM-107. Check one local image without exposing ports or contacting providers.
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

for profile in Scaffold:Edge Scaffold:Dispatcher Scaffold:Preprocessor Direct:Edge Direct:Dispatcher; do
    stage=${profile%:*}
    role=${profile#*:}
    settings=(--env Intelliman__Direct__Enabled=false)
    if [[ "$stage" == Direct ]]; then
        settings=(--env Intelliman__Direct__Enabled=true
            --env Intelliman__Storage__Media=https://exampletest.blob.core.windows.net)
        if [[ "$role" == Edge ]]; then
            settings+=(--env Intelliman__Storage__ApplicationState=https://exampletest.table.core.windows.net
                --env Intelliman__ConfigurationVersion=synthetic-v1
                --env Intelliman__Routes__FacebookPage__pages__SourceId=example
                --env Intelliman__Routes__FacebookPage__pages__Destinations__0=north)
        else
            settings+=(--env Intelliman__WhatsApp__AccountAlias=sender
                --env Intelliman__Destinations__north__GroupId=100@g.us)
        fi
    fi
    facebook=false
    if [[ "$role" == Edge ]]; then facebook=true; fi
    container=$(docker run --detach --rm --pull=never --network none --read-only \
        --tmpfs /tmp:rw,noexec,nosuid --cap-drop=ALL --security-opt no-new-privileges \
        --env ASPNETCORE_ENVIRONMENT=Development --env Intelliman__Environment=TEST \
        --env "Intelliman__Role=$role" --env "Intelliman__Watchers__FacebookPage__Enabled=$facebook" \
        "${settings[@]}" "$image")
    for attempt in {1..30}; do
        if get_endpoint health >/dev/null 2>&1; then break; fi
        if [[ "$attempt" == 30 ]]; then
            echo "$role did not become healthy" >&2
            exit 1
        fi
        sleep 1
    done
    get_endpoint alive >/dev/null
    get_endpoint scaffold | jq -e --arg stage "$stage" --arg role "$role" --argjson facebook "$facebook" '
        .stage == $stage and .role == $role and .environment == "TEST" and .activeIntegrations == []
        and .configuredWatchers == {whatsApp: false, facebookPage: $facebook}
    ' >/dev/null
    echo "PASS - $stage $role readiness, liveness and isolated configuration"
    stop_role
done
