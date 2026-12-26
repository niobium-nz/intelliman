#!/usr/bin/env bash
# IM-103 and IM-107. Check one local image without exposing ports or contacting providers.
set -euo pipefail
# Bind image qualification to the exact checked-in runtime schema marker.
# The common profile below exercises the actual matching runtime settings.
# Missing, altered or noncanonical metadata cannot pass image verification.
schema_marker="$(dirname "${BASH_SOURCE[0]}")/onboarding-runtime-schema.json"
cmp -s "$schema_marker" <(printf '%s\n' '{"schema":"common-v2"}') || {
    echo "Missing or unrecognized checked onboarding runtime schema." >&2
    exit 1
}
# Pin local tag inputs once too. Use this immutable ID for every profile.
image=$(docker image inspect "${1:?Pass the local Server image reference}" | jq -er '
  select(length == 1) | .[0]
  | select(.Os == "linux" and .Architecture == "amd64"
           and (.Config.User | test("^[1-9][0-9]*$")))
  | .Id | select(test("^sha256:[0-9a-f]{64}$"))
') || {
    echo "Expected one non-root Linux AMD64 image with a local image ID." >&2
    exit 1
}

# A published image must implement the standalone identity command, and a
# rejected command must never fall through to starting a Server. No network.
if [[ "$(docker image inspect "$image" --format '{{index .Config.Labels "nz.co.niobium.intelliman.edge-identity-check"}}')" = 1 ]]; then
    identity_rc=0
    identity_output=$(docker run --rm --pull=never --network none --read-only \
      --entrypoint dotnet "$image" /app/Intelliman.Server.dll --edge-identity PROD storage 2>&1) || identity_rc=$?
    test "$identity_rc" = 2
    test "$identity_output" = 'Edge identity check rejected. No exchange requested.'
fi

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
    ' check "$1" | tr -d '\r' | awk -v expected="${2:-200}" '
        NR == 1 && $2 != expected { exit 1 }
        !body && tolower($1) == "allow:" && $2 == "POST" { post = 1 }
        body { print }
        /^$/ { body = 1 }
        END { if (!body || (expected == 405 && !post)) exit 1 }
    '
}

wait_for_host() {
    for attempt in {1..30}; do
        if get_endpoint health "${1:-200}" >/dev/null 2>&1; then break; fi
        if [[ "$attempt" == 30 ]]; then
            echo "Container did not reach the expected readiness status ${1:-200}" >&2
            exit 1
        fi
        sleep 1
    done
    get_endpoint alive >/dev/null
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
    wait_for_host
    get_endpoint scaffold | jq -e --arg stage "$stage" --arg role "$role" --argjson facebook "$facebook" '
        .stage == $stage and .role == $role and .environment == "TEST" and .activeIntegrations == []
        and .configuredWatchers == {whatsApp: false, facebookPage: $facebook}
    ' >/dev/null
    echo "PASS - $stage $role readiness, liveness and isolated configuration"
    stop_role
done

# IM-111. Use the release host, synthetic settings and no Dapr or WAHA process.
# Test the private command with no supervisor or account. Other modes must refuse to connect.
for suffix in test prod; do
    environment=$(printf '%s' "$suffix" | tr '[:lower:]' '[:upper:]')
    for mode in standby operator worker; do
        # Match the ARM string(bool) values in DirectWorker.bicep.
        runtime=False
        worker=False
        if [[ "$mode" != standby ]]; then runtime=True; fi
        if [[ "$mode" == worker ]]; then worker=True; fi
        bus="intelliman-sender-$suffix-bus"
        container=$(docker run --detach --rm --pull=never --network none --read-only \
            --tmpfs /tmp:rw,noexec,nosuid --cap-drop=ALL --security-opt no-new-privileges \
            --env ASPNETCORE_ENVIRONMENT=Production --env "Intelliman__Environment=$environment" \
            --env Intelliman__Role=Dispatcher --env Intelliman__Direct__Enabled=true \
            --env Intelliman__ConfigurationVersion=synthetic-v1 \
            --env "Intelliman__Storage__Media=https://example$suffix.blob.core.windows.net/" \
            --env Intelliman__WhatsApp__AccountAlias=sender \
            --env "Intelliman__WhatsApp__Runtime__Enabled=$runtime" \
            --env "Intelliman__Dispatch__Enabled=$worker" \
            --env "Intelliman__Dapr__PubSubName=$bus" \
            --env "Intelliman__Dapr__PublisherAppId=intelliman-edge-$suffix" \
            --env Intelliman__Dapr__PublisherComponent=intelliman-edge-queues \
            --env Intelliman__Destinations__north__GroupId=100@g.us \
            --env "WHATSAPP_SENDER_GUARD_KEY=$(printf '%064d' 0)" \
            --env WHATSAPP_SENDER_OPERATOR_KEY=only-for-isolated-image-verification \
            "$image")
        wait_for_host
        get_endpoint scaffold 404 >/dev/null
        get_endpoint operator/whatsapp/sender/status 404 >/dev/null
        result=0
        status=$(docker exec "$container" timeout 15 dotnet /app/Intelliman.Server.dll \
            --sender-session "$environment" status 2>&1) || result=$?
        [[ "$result" == 2 ]]
        if [[ "$mode" == operator ]]; then
            [[ "$status" == "Sender status unavailable. Check the private operator replica." ]]
        else
            [[ "$status" == "Sender command rejected. Check the operator profile and environment." ]]
        fi
        if [[ "$mode" == worker ]]; then
            get_endpoint dapr/subscribe | jq -e --arg bus "$bus" '
                length == 1 and .[0].pubsubname == $bus
                and .[0].topic == "dispatchpostcommand"
                and .[0].route == "/dapr/receive"
            ' >/dev/null
        else
            get_endpoint dapr/subscribe 404 >/dev/null
        fi
        echo "PASS - isolated $environment Dispatcher $mode readiness and subscription policy"
        stop_role
    done
done

# #171. Check the actual embedded operator UI in the published image, while
# neither credentials, Azure, WAHA, nor delivery are available to the host.
operator_profiles=(TEST:Dispatcher TEST:Edge)
if [[ "$(docker image inspect "$image" --format '{{index .Config.Labels "nz.co.niobium.intelliman.edge-identity-check"}}')" = 1 ]]; then
    operator_profiles+=(PROD:Dispatcher)
fi
for operator_profile in "${operator_profiles[@]}"; do
    operator_stage=${operator_profile%:*}
    operator_role=${operator_profile#*:}
    operator_options="Intelliman__WhatsAppOnboarding__"
    role_settings=()
    if [[ "$operator_role" == Edge ]]; then
        role_settings+=(--env Intelliman__WhatsAppOnboarding__TenantId=1ffd0eff-5fe3-420e-8d89-d6196e215659
            --env Intelliman__WhatsAppOnboarding__TokenFile=/tmp/no-token-is-mounted)
    fi
    container=$(docker run --detach --rm --pull=never --network none --read-only \
        --tmpfs /tmp:rw,noexec,nosuid --cap-drop=ALL --security-opt no-new-privileges \
        --env ASPNETCORE_ENVIRONMENT=Production --env ASPNETCORE_URLS=http://127.0.0.1:8080 \
        --env "Intelliman__Environment=$operator_stage" --env "Intelliman__Role=$operator_role" \
        --env Intelliman__WhatsAppOnboarding__Enabled=true \
        --env "${operator_options}TableEndpoint=https://fictionalcatalog.table.core.windows.net" \
        --env "${operator_options}ClientId=34e51583-426c-483d-afd3-98da5301339d" \
        --env "${operator_options}OperatorKey=fictional-operator-credential-used-in-image-test" \
        --env "${operator_options}RuntimeKey=fictional-runtime-credential-used-in-image-test" \
        "${role_settings[@]}" "$image")
    wait_for_host
    get_endpoint operator/whatsapp/onboarding | grep -F 'WhatsApp accounts' >/dev/null
    get_endpoint operator/whatsapp/onboarding/style.css >/dev/null
    get_endpoint operator/whatsapp/onboarding/app.js >/dev/null
    get_endpoint operator/whatsapp/onboarding/api/accounts 401 >/dev/null
    get_endpoint dapr/subscribe 404 >/dev/null
    get_endpoint events/whatsapp/reader 404 >/dev/null
    get_endpoint operator/whatsapp/sender/status 404 >/dev/null
    if [[ "$operator_role" == Dispatcher ]]; then
        # Same actual nonlegacy private console bridge used by the owner (no live credentials).
        frame=$(printf '%s' '{"method":"GET","path":"/operator/whatsapp/onboarding","authorization":null,"body":null,"requestId":"eeeeeeeeeeeeeeeeeeeeeeee"}' | base64 -w0)
        bridge=$(printf '%s\n' "$frame" | docker exec -i "$container" dotnet /app/Intelliman.Server.dll --onboarding-console-bridge)
        grep -Fxq INTELLIMAN_171_BRIDGE_READY <<< "$bridge"
        sed -n 's/^I171 //p' <<< "$bridge" | base64 -d | jq -e '.status == 200 and .requestId == "eeeeeeeeeeeeeeeeeeeeeeee" and .type == "text/html; charset=utf-8"' >/dev/null
        echo "PASS - isolated $operator_stage private console bridge served the real operator page."
    fi
    stop_role
    echo "PASS - isolated $operator_stage $operator_role embedded onboarding UI, authenticated catalog and no delivery endpoints"
done

# The initial PROD deployment must boot even if Azure briefly places a replica.
# This exact image profile has no destinations, account session, or subscription.
container=$(docker run --detach --rm --pull=never --network none --read-only \
    --tmpfs /tmp:rw,noexec,nosuid --cap-drop=ALL --security-opt no-new-privileges \
    --env ASPNETCORE_ENVIRONMENT=Production --env Intelliman__Environment=PROD \
    --env Intelliman__Role=Dispatcher --env Intelliman__Direct__Enabled=false \
    --env Intelliman__ConfigurationVersion=prod-standby-unbound-v1 \
    --env Intelliman__WhatsApp__Runtime__Enabled=False --env Intelliman__Dispatch__Enabled=False \
    "$image")
wait_for_host
get_endpoint scaffold 404 >/dev/null
get_endpoint operator/whatsapp/sender/status 404 >/dev/null
get_endpoint dapr/subscribe 404 >/dev/null
result=0
status=$(docker exec "$container" timeout 15 dotnet /app/Intelliman.Server.dll \
    --sender-session PROD status 2>&1) || result=$?
[[ "$result" == 2 && "$status" == "Sender command rejected. Check the operator profile and environment." ]]
echo "PASS - isolated PROD standby starts without destinations or active integrations"
stop_role

# IM-108, IM-109 and IM-111. Run the actual Edge host with disposable TEST settings.
# The container can only reach its own loopback. No sidecar or reader runs here.
for profile in pages reader both; do
    settings=()
    if [[ "$profile" != reader ]]; then
        settings+=(--env Intelliman__Watchers__FacebookPage__Enabled=true
            --env Intelliman__Watchers__FacebookPage__Backend=ScrapeCreatorsPublic
            --env Intelliman__Watchers__FacebookPage__Polling__Enabled=true
            --env Intelliman__Watchers__FacebookPage__Polling__IntervalSeconds=600
            --env Intelliman__Watchers__FacebookPage__Polling__BatchLimit=1
            --env Intelliman__Watchers__FacebookPage__Polling__TimeoutSeconds=2
            --env Intelliman__Watchers__FacebookPage__Sources__example__PageId=125
            --env Intelliman__Watchers__FacebookPage__Sources__example__StartUtc=2026-01-01T00:00:00Z
            --env Intelliman__Routes__FacebookPage__pages__SourceId=example
            --env Intelliman__Routes__FacebookPage__pages__Destinations__0=north
            --env SCRAPECREATORS_API_KEY=synthetic-page-credential-for-image-check)
    fi
    readiness=200
    if [[ "$profile" != pages ]]; then
        readiness=503
        settings+=(--env Intelliman__Watchers__WhatsApp__Enabled=true
            --env Intelliman__Watchers__WhatsApp__Capture__Enabled=true
            --env Intelliman__Watchers__WhatsApp__Waha__Port=3000
            --env Intelliman__Watchers__WhatsApp__AccountAlias=reader
            --env Intelliman__Watchers__WhatsApp__Sources__inbox__GroupId=111@g.us
            --env Intelliman__Routes__WhatsApp__group__SourceId=inbox
            --env Intelliman__Routes__WhatsApp__group__Destinations__0=north
            --env WHATSAPP_READER_WAHA_API_KEY=synthetic-reader-api-key-for-image-check
            --env WHATSAPP_READER_WEBHOOK_KEY=synthetic-reader-hook-key-for-image-check
            --env WHATSAPP_READER_OPERATOR_KEY=synthetic-reader-operator-key-for-image-check)
    fi
    container=$(docker run --detach --rm --pull=never --network none --read-only \
        --tmpfs /tmp:rw,noexec,nosuid --cap-drop=ALL --security-opt no-new-privileges \
        --env ASPNETCORE_ENVIRONMENT=Production --env ASPNETCORE_URLS=http://127.0.0.1:8080 \
        --env Intelliman__Environment=TEST --env Intelliman__Role=Edge \
        --env Intelliman__Direct__Enabled=true --env Intelliman__PipelineMode=Direct \
        --env Intelliman__Dapr__PubSubName=intelliman-edge-queues \
        --env Intelliman__ConfigurationVersion=synthetic-v1 \
        --env Intelliman__Storage__Media=https://exampletest.blob.core.windows.net \
        --env Intelliman__Storage__ApplicationState=https://exampletest.table.core.windows.net \
        "${settings[@]}" "$image")
    wait_for_host "$readiness"
    get_endpoint scaffold 404 >/dev/null
    get_endpoint dapr/subscribe 404 >/dev/null
    get_endpoint operator/whatsapp/reader/status 404 >/dev/null
    # A private status process must exit without starting another Server or watcher.
    result=0
    status=$(docker exec "$container" timeout 15 dotnet /app/Intelliman.Server.dll \
        --reader-session TEST status 2>&1) || result=$?
    [[ "$result" == 2 ]]
    if [[ "$profile" == pages ]]; then
        [[ "$status" == "Reader command rejected. Check the staged Edge profile and command." ]]
        get_endpoint events/whatsapp/reader 404 >/dev/null
    else
        [[ "$status" == "Reader checks incomplete. No change requested." ]]
        get_endpoint events/whatsapp/reader 405 >/dev/null
        # An unsigned JSON body must not reach capture.
        docker exec "$container" bash -ec '
            exec 3<>/dev/tcp/127.0.0.1/8080
            printf "POST /events/whatsapp/reader HTTP/1.0\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}" >&3
            cat <&3
        ' | awk 'NR == 1 { code = $2 } END { exit code != 404 }'
    fi
    echo "PASS - isolated TEST Edge $profile liveness, readiness $readiness and webhook policy"
    stop_role
done
