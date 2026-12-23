#!/usr/bin/env bash
# Private TEST host only. Fetch public source, not an external executable.
set -euo pipefail
umask 077
test "${Intelliman__Environment:-}" = TEST
test "${Intelliman__Role:-}" = Dispatcher
revision=${INTELLIMAN_SOURCE_REVISION:-}
[[ "$revision" =~ ^[a-f0-9]{40}$ ]]
build=$(mktemp -d /tmp/intelliman-operator.XXXXXXXX)
git init -q "$build/source"
git -C "$build/source" -c http.followRedirects=false fetch --quiet --no-tags --depth=1 'https://github.com/niobium-nz/intelliman.git' "$revision"
test "$(git -C "$build/source" rev-parse FETCH_HEAD)" = "$revision"
git -C "$build/source" -c advice.detachedHead=false checkout --quiet --detach "$revision"
cd "$build/source"
dotnet restore src/Intelliman.Server/Intelliman.Server.csproj --locked-mode --verbosity quiet
dotnet publish src/Intelliman.Server/Intelliman.Server.csproj --no-restore -c Release --output "$build/release" --verbosity quiet
test -f "$build/release/Intelliman.Server.dll"
ln -s "$build/release" /tmp/intelliman-onboarding-release
exec dotnet /tmp/intelliman-onboarding-release/Intelliman.Server.dll
