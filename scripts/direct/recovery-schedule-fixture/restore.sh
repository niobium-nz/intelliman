#!/usr/bin/env bash
# Same helper is executed in the job and offline preflight. No cloud credential,
# network command, SDK provider call, or broker operation occurs here.
set -euo pipefail
umask 077
work="${1:?fixture workspace missing}"
test "$(dotnet --version)" = 10.0.405
test -d "$work/feed" && test -d "$work/app" && test -d "$work/framework" && test -d "$work/app/scripts/direct/recovery-schedule-fixture"
test ! -e "$work/packages"
mkdir -m700 "$work/packages"
export NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache" NUGET_PLUGINS_CACHE_PATH="$work/plugins-cache"
unset NUGET_FALLBACK_PACKAGES NUGET_CREDENTIALPROVIDERS_PATH NUGET_PLUGIN_PATHS
test "$(grep -c . "$work/package-inventory")" = 70
test "$(grep -c . "$work/flat-inventory")" = 70
test "$(find "$work/feed" -mindepth 1 -maxdepth 1 -type f -name '*.nupkg' | wc -l)" = 70
test "$(find "$work/feed" -mindepth 1 -maxdepth 1 | wc -l)" = 70
# Cross-check that flattening preserves the exact pinned original filename/hash set.
awk '{name=$2; sub(/^.*\//,"",name); print $1 "  " name}' "$work/package-inventory" | sort > "$work/expected-flat-inventory"
sort "$work/flat-inventory" > "$work/observed-flat-inventory"
cmp "$work/expected-flat-inventory" "$work/observed-flat-inventory"
(cd "$work/feed"; sha256sum --check --strict --status "$work/flat-inventory")
# Explicit config and command line both select the same one local feed. A flat
# source requires only nupkg files, not the hierarchical NuGet init metadata.
cat > "$work/local.NuGet.Config" <<'NUGET_CONFIG'
<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <packageSources><clear /></packageSources>
  <fallbackPackageFolders><clear /></fallbackPackageFolders>
</configuration>
NUGET_CONFIG
cd "$work/app/scripts/direct/recovery-schedule-fixture"
common=(-p:IntellimanSource="$work/app" -p:NiobiumReliabilitySourceRoot="$work/framework" -p:GeneratePackageOnBuild=false -p:RestoreLockedMode=false -p:NuGetAudit=false -p:RestoreAdditionalProjectSources= -p:RestoreFallbackFolders= -m:1 -nr:false)
projects=("$work/framework/Niobium.WhatsApp.Waha/Niobium.WhatsApp.Waha.csproj" "$work/framework/Niobium.Messaging.Dapr/Niobium.Messaging.Dapr.csproj" "$work/framework/Niobium.Messaging.ServiceBus/Niobium.Messaging.ServiceBus.csproj" RecoveryScheduleFixture.csproj)
for p in "${projects[@]}"; do
 dotnet restore "$p" --configfile "$work/local.NuGet.Config" --source "$work/feed" --packages "$work/packages" --no-http-cache --force "${common[@]}" --verbosity quiet
done
# Verify each restored nupkg's raw hash against the approved feed before compilation.
# NuGet global package layout is read only here; do not use it as a feed.
while read -r sha path; do
  test -n "$sha" || continue
  printf '%s  %s\n' "$sha" "$work/packages/$path" | sha256sum --check --strict --status
done < "$work/package-inventory"
test "$(find "$work/packages" -type f -name '*.nupkg' | wc -l)" = 70
for p in "${projects[@]}"; do
 dotnet build "$p" --no-restore -c Release "${common[@]}" --verbosity quiet
done
dotnet bin/Release/net10.0/RecoveryScheduleFixture.dll --self-test
