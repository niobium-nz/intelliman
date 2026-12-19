#!/bin/sh
# Ephemeral Azurite. The Linux runner shares its loopback, the Mac uses a private guest network.
set -eu
export AZURITE_ACCOUNTS="devstoreaccount1:$(cat /ssl/azurite-key)"
exec azurite --inMemoryPersistence --disableTelemetry --blobHost "$1" --blobPort 10443 --tableHost "$1" --tablePort 10445 \
    --cert /ssl/server.crt --key /ssl/server.key --silent --skipApiVersionCheck
