#!/usr/bin/env bash
# IM-111 (#17). Stage a standalone TEST probe. No cloud calls or job start.
set -euo pipefail
umask 077
cd "$(git rev-parse --show-toplevel)"
work=${1:?Pass an absolute path to a new private directory}
[[ "$work" = /* ]]
mkdir -m 700 "$work"
project=scripts/direct/edge/storage
dotnet restore "$project" --locked-mode --artifacts-path "$work/build" -p:StorageJob=true
dotnet build "$project" --no-restore -c Release --artifacts-path "$work/build" -p:StorageJob=true \
    -p:DebugType=None -p:DebugSymbols=false
dll="$work/build/bin/Intelliman.EdgeStorageCheck/release/Intelliman.EdgeStorageCheck.dll"
# No framework files, appsettings, private inputs or runtime credentials.
cp src/Intelliman.AppHost/TestStorageJob.bicep scripts/ci/direct-release.json "$work/"
gzip -nc "$dll" > "$work/probe.gz"
shasum -a 256 < "$dll" | cut -d' ' -f1 | tr -d '\n' > "$work/probe.sha256"
test "$(wc -c < "$work/probe.sha256")" -eq 64
test "$(wc -c < "$work/probe.gz")" -le 32768
echo "TEST storage job staged for Bicep compilation."
