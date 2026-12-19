#!/usr/bin/env bash
# IM-112 (#18). Shared by the Apple Container and Linux Docker runners.
# The caller owns a private temporary directory, sets binary and installs cleanup.
input="$work/input"
ssl="$work/ssl"
mkdir -p "$input/redis" "$input/src/Intelliman.Server" "$ssl"
install -m 755 "$binary" "$input/daprd"
[[ $(shasum -a 256 < "$input/daprd" | cut -d' ' -f1) == a568d820d42c80964759af9857a40549e2f573aaab4db53a71c9a25b12f05a35 ]] || exit 2
redis=docker.io/library/redis@sha256:7f7d30b7fdd09467bac58198a1f166dd69789d348d4fe859cccb20e0cf287fbe
redis_tools='cp -L /lib/ld-musl-x86_64.so.1 /usr/lib/libssl.so.3 /usr/lib/libcrypto.so.3 /usr/local/bin/redis-server /usr/local/bin/redis-cli /out/'
node_sha=a7ec1b37e6ff9d187e4198c5b6df9a4eb1c74dd31804fb3bac55cc4ceca1ac01

stage='test assembly build'
project=scripts/direct/edge/storage
dotnet restore "$project" --locked-mode --artifacts-path "$work/build" -m:1 > "$work/check-restore.log" 2>&1
dotnet build "$project" --no-restore -c Release --artifacts-path "$work/build" -m:1 > "$work/check-build.log" 2>&1
assembly="$work/build/bin/Intelliman.EdgeStorageCheck/release/Intelliman.EdgeStorageCheck.dll"
test -s "$assembly"
project=tests/Intelliman.Server.Tests
dotnet restore "$project" --locked-mode --artifacts-path "$work/build" -m:1 > "$work/restore.log" 2>&1
dotnet build "$project" --no-restore -c Release --artifacts-path "$work/build" \
    -p:DirectRelayLab=true -p:StorageCheckAssembly="$assembly" -m:1 > "$work/build.log" 2>&1
mv "$work/build/bin/Intelliman.Server.Tests/release" "$input/linux"
cp Intelliman.slnx scripts/direct/local/{relay.cjs,relay-guard.cjs,guest.sh} "$input/"
mkdir "$input/direct" "$input/poc"
cp scripts/direct/guard.cjs "$input/direct/"
cp scripts/poc/sender-version.cjs "$input/poc/"
manifest="$input/linux/MvcTestingAppManifest.json"
jq 'map_values("/lab/src/" + (split("/") | last))' "$manifest" > "$work/manifest"
mv "$work/manifest" "$manifest"

stage='private storage'
cp scripts/direct/local/{probe.cjs,storage.sh} "$ssl/"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -keyout "$ssl/server.key" -out "$ssl/server.crt" \
    -subj '/CN=devstoreaccount1.blob.localhost' \
    -addext 'subjectAltName=DNS:devstoreaccount1.blob.localhost,DNS:devstoreaccount1.table.localhost' 2>/dev/null
openssl rand -base64 32 | tr -d '\n' > "$ssl/azurite-key"

check_relay_node() {
    [[ $(shasum -a 256 < "$input/node" | cut -d' ' -f1) == "$node_sha" ]]
}

report_relay() {
    python3 -I -B scripts/ci/check_relay_report.py "$1" < "$work/result"
}
