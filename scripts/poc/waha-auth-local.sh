#!/usr/bin/env bash
# IM-102 F03. Four fresh runtimes share only synthetic NOWEB files.
set -euo pipefail
image=devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf
export INTELLIMAN_STORAGE_FIXTURE
INTELLIMAN_STORAGE_FIXTURE=$(cat /proc/sys/kernel/random/uuid)
volume=$(docker volume create)
[[ $volume =~ ^[a-f0-9]{64}$ ]] || exit 1
trap 'docker volume rm "$volume" >/dev/null' EXIT
mount="type=volume,source=$volume,target=/tmp/intelliman-auth-lab/noweb,volume-nocopy"
script="$(dirname "$0")/waha-auth.cjs"

for phase in seed readonly update verify; do
    opts=$mount
    if [[ $phase == readonly || $phase == verify ]]; then opts+=,readonly; fi
    if ! result=$(timeout 180 docker run --rm -i --network none --read-only --log-driver none \
        --user 0:0 --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:rw,noexec,nosuid \
        --mount "$opts" -e INTELLIMAN_STORAGE_FIXTURE -w /app --entrypoint /usr/local/bin/node \
        "$image" - "$phase" < "$script" 2>/dev/null); then
        echo "FAIL  Isolated NOWEB storage phase $phase." >&2
        exit 1
    fi
    if [[ $phase == update && $result == REPAIR_INCLUDES_CONTENT ]]; then
        echo "RISK  NOWEB recovery diagnostics included the synthetic file contents."
    elif [[ $phase == readonly && $result == REMOVAL_UNCONFIRMED ]]; then
        echo "RISK  A read-only removal returned without an error but the synthetic key remained."
    elif [[ $result != OK ]]; then
        echo "FAIL  Unexpected storage response during $phase." >&2
        exit 1
    fi
    echo "Completed isolated NOWEB storage phase $phase."
done
