#!/bin/sh
# IM-109 (#15). Only the test process consumes stdin. No real sender or broker.
set -eu
if [ "$INTELLIMAN_ALBUM_MODE" = fixture ] && [ "$EMULATOR" = 127.0.0.1 ]; then
    test "$(ls /sys/class/net)" = lo
fi
echo "$EMULATOR devstoreaccount1.blob.localhost" >> /etc/hosts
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
