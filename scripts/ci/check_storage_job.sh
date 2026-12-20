#!/usr/bin/env bash
# IM-111 (#17). The caller has compiled the staged job and built the local Server image.
set -euo pipefail
umask 077
work=${1:?Expected a new private working directory}
image=${2:?Expected the locally verified Linux Server image ID}
node=${3:?Expected the verified Node binary}
[[ "$image" =~ ^sha256:[0-9a-f]{64}$ ]]
mkdir -m 700 "$work"
install -m 755 "$node" "$work/node"
cp scripts/direct/local/storage-job.cjs scripts/ci/direct-release.json "$work/"
cp "$RUNNER_TEMP/storage-job/TestStorageJob.json" "$work/"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -keyout "$work/key" -out "$work/cert" \
    -subj '/CN=intellimanstdtest.blob.core.windows.net' \
    -addext 'subjectAltName=DNS:intellimanstdtest.blob.core.windows.net,DNS:intellimanstdtest.table.core.windows.net' 2>/dev/null
# Only the fixture needs a privileged port. The job itself runs as 1654.
docker run --rm --platform linux/amd64 --network none --pull never --security-opt no-new-privileges \
    --volume "$work:/input:ro" --entrypoint /bin/bash --user 0 "$image" -ec '
    test "$(ls /sys/class/net)" = lo
    echo "127.0.0.1 intellimanstdtest.table.core.windows.net intellimanstdtest.blob.core.windows.net" >>/etc/hosts
    exec /input/node /input/storage-job.cjs
'
