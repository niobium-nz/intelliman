#!/usr/bin/env bash
# IM-102 #8. No runtime, account, credential, mounted data, published port or network.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
image=docker.io/devlikeapro/waha@sha256:10269d02a020472ca6ed6d58a3a7c3a67cae6a551bb45ebdfe3492077121feaf
cat scripts/poc/sender-destinations.cjs scripts/poc/noweb-payload.cjs | \
    docker run --rm -i --network none --read-only --user 65534:65534 --cap-drop ALL \
    --log-driver none --security-opt no-new-privileges --workdir /app \
    --tmpfs /tmp:rw,nosuid,nodev,mode=1777 --env HOME=/tmp \
    --entrypoint /usr/local/bin/node "$image" -
