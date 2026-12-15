#!/usr/bin/env bash
# IM-102 (#8) F04. Fresh, offline, unpaired WAHA only.
set -euo pipefail
image=devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf
lab=$(mktemp -d)
trap 'unlink "$lab/test-waha-guard.mjs" || true; unlink "$lab/waha-session.mjs" || true; rmdir "$lab"' EXIT
install -m 644 "$(dirname "$0")"/{test-waha-guard,waha-session}.mjs "$lab"
chmod 755 "$lab"

timeout 120 docker run --rm --init --network none --log-driver none --read-only \
    --cap-drop ALL --security-opt no-new-privileges --user 1654:1654 \
    --tmpfs /tmp:rw,nosuid,nodev --tmpfs /app/.sessions:rw,nosuid,nodev,mode=1777 \
    --mount "type=bind,source=$lab,target=/lab,readonly" \
    -w /app --entrypoint /usr/local/bin/node "$image" /lab/test-waha-guard.mjs
