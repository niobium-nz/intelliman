#!/bin/sh
# IM-109 (#15). Only the test process consumes stdin. No real sender or broker.
set -eu
if [ "$INTELLIMAN_ALBUM_MODE" = fixture ] && [ "$EMULATOR" = 127.0.0.1 ]; then
    test "$(ls /sys/class/net)" = lo
fi
echo "$EMULATOR devstoreaccount1.blob.localhost devstoreaccount1.table.localhost" >> /etc/hosts
mkdir -p /lab/src/Intelliman.Server
cp /input/Intelliman.slnx /lab/
cp -R /input/linux /lab/
cp /app/appsettings.json /lab/src/Intelliman.Server/
cp -f /app/*.dll /lab/linux/
for dll in /lab/linux/Intelliman.*.dll /lab/linux/Niobium.*.dll; do
    [ "$dll" = /lab/linux/Intelliman.Server.Tests.dll ] && continue
    cmp "/app/$(basename "$dll")" "$dll"
done
chmod -R a+rX /lab
cp /input/azurite-key /run/
chown 1654:1654 /run/azurite-key
cat /etc/ssl/certs/ca-certificates.crt /input/server.crt > /run/album-ca.crt
export SSL_CERT_FILE=/run/album-ca.crt
export HOME=/tmp
cd /lab/linux
if ! setpriv --reuid 1654 --regid 1654 --clear-groups dotnet Intelliman.Server.Tests.dll \
    --results-directory /tmp/results --filter 'FullyQualifiedName=Intelliman.Server.Tests.PagePollingTests.CheckPublicAlbumAsync' >/dev/null 2>&1; then
    if test -s /tmp/album-stage; then
        printf 'Stage %s\n' "$(cat /tmp/album-stage)"
    fi
    exit 1
fi
cat /tmp/album-result

# The real hosted routing + Azure Table SDK acceptance uses only the
# already isolated fixture emulator; never execute it in live album mode.
if [ "$INTELLIMAN_ALBUM_MODE" = fixture ]; then
    test "$(ls /sys/class/net)" = lo
    export INTELLIMAN_ROUTING_STORAGE_FIXTURE=1
    if ! setpriv --reuid 1654 --regid 1654 --clear-groups dotnet Intelliman.Server.Tests.dll         --results-directory /tmp/routing-results         --filter 'FullyQualifiedName=Intelliman.Server.Tests.HostedRoutingStorageFixtureTests.ActualHostedRoutingAndPersistentRoleBoundTableReadback'         --minimum-expected-tests 1 >/dev/null 2>&1; then
        stage=$(cat /tmp/routing-storage-stage 2>/dev/null || printf '%s' unknown)
        case "$stage" in isolation|table-create|role-seed|hosted-mapped-endpoints|reader-groups|unknown-reader|preview|preview-bytes|preview-readback|save|save-receipt|duplicate-save|prepare|prepare-receipt|independent-table-read|reopened-host|final-readback|planner-handoff) ;; *) stage=unknown ;; esac
        printf 'Stage routing-storage %s\n' "$stage"
        status=$(cat /tmp/routing-storage-http 2>/dev/null || true)
        if printf '%s\n' "$status" | grep -Ex '[1-5][0-9]{2} expected [1-5][0-9]{2}' >/dev/null; then
            printf 'Routing HTTP status %s\n' "$status"
        fi
        exit 1
    fi
    cat /tmp/routing-storage-result
    # Only the fixture guest has these six known synthetic point-read rows.
    # The host captures them in private tmpfs, never the Docker log or CI log.
    test -s /tmp/routing-storage-handoff
    test "$(wc -c < /tmp/routing-storage-handoff)" -le 16385
    cat /tmp/routing-storage-handoff
fi
