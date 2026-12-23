#!/bin/sh
# Private #171 provider: only NOWEB session configuration/auth lives on the durable share.
# WAHA performs SQLite metadata migrations on the container-local filesystem.
set -eu
umask 077

test "$#" -eq 1
mount=/mnt/onboarding
filesystem=$1
case "$filesystem" in
    cifs|ext4|xfs|btrfs|overlay|tmpfs) ;;
    *) echo 'Onboarding authentication filesystem is unsupported.' >&2; exit 66 ;;
esac
awk -v path="$mount" -v fs="$filesystem" '
    $5 == path {
        for (i = 7; i < NF; i++) if ($i == "-" && $(i+1) == fs) ok=1
    }
    END { exit !ok }
' /proc/self/mountinfo || {
    echo 'Onboarding authentication volume is not mounted as expected.' >&2
    exit 66
}

# Never fall back to the container filesystem for missing durable authentication.
if test ! -d "$mount/noweb"; then
    mkdir "$mount/noweb"
fi
test ! -L "$mount/noweb"
runtime=$(mktemp -d /tmp/intelliman-onboarding-waha.XXXXXXXX)
mkdir "$runtime/metadata"
ln -s "$mount/noweb" "$runtime/noweb"

export WAHA_LOCAL_STORE_BASE_DIR="$runtime"
export WAHA_NAMESPACE=metadata
export WAHA_SESSION_NAMESPACE=noweb
export WAHA_WORKER_RESTART_SESSIONS=False
export WHATSAPP_RESTART_ALL_SESSIONS=False
exec node /app/dist/main
