#!/bin/sh
# IM-112 (#18). Run inside the checked Server image with synthetic inputs only.
set -eu
if [ "$EMULATOR" = 127.0.0.1 ]; then
    test "$(ls /sys/class/net)" = lo
fi
echo "$EMULATOR devstoreaccount1.blob.localhost devstoreaccount1.table.localhost" >> /etc/hosts
cp /ssl/azurite-key /ssl/server.crt /run/
mkdir /lab
cp -R /input/. /lab/
cp /app/appsettings.json /lab/src/Intelliman.Server/
test ! -e /app/Intelliman.Server.Tests.dll
test ! -e /app/Intelliman.EdgeStorageCheck.dll
cp -f /app/*.dll /app/Intelliman.Server.deps.json /app/Intelliman.Server.runtimeconfig.json /lab/linux/
# Fail if test output would silently supply a missing product or adapter assembly.
for dll in /lab/linux/Intelliman.*.dll /lab/linux/Niobium.*.dll; do
    [ "$dll" = /lab/linux/Intelliman.Server.Tests.dll ] && continue
    [ "$dll" = /lab/linux/Intelliman.EdgeStorageCheck.dll ] && continue
    cmp "/app/$(basename "$dll")" "$dll"
done
install -m 0444 /lab/linux/Intelliman.EdgeStorageCheck.dll /app/
chmod -R a+rX /lab
chmod 755 /lab/node /lab/daprd /lab/redis/*
chown 1654:1654 /run/azurite-key /run/server.crt
cd /tmp
exec setpriv --reuid 1654 --regid 1654 --clear-groups /lab/node /lab/relay.cjs
