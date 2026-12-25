#!/usr/bin/env bash
# Exact local flat-cache proof, never deploys or starts an Azure job.
set -Eeuo pipefail
umask 077
stage=restore-arguments
progress(){ stage="$1"; printf 'BOOT retry-fixture stage=%s\n' "$stage"; }
failed(){ rc=$?; printf 'FAIL bootstrap stage=%s rc=%s\n' "$stage" "$rc" >&2; exit "$rc"; }
trap failed ERR
progress restore-arguments
work=$(realpath "${1:?new work directory}");source=$(realpath "${2:?exact fixture source}");fixture="$source/scripts/direct/target-retry-fixture"
progress restore-sdk
test "$(dotnet --version)" = 10.0.405
progress exact-product-tree
# Exact normal main source/project/lock graph; successor adds fixture files only.
test "$(git -C "$source" rev-parse HEAD:src)" = d23e184ab0896fa46b4df7c20ca63d5c6cef90ce
test "$(git -C "$source" rev-parse HEAD:Directory.Build.props)" = 4327cc89e9fbeed79f126766508333623d71cb59
test "$(git -C "$source" rev-parse HEAD:Directory.Build.targets)" = 611396a35dd02f22aa28c99e3cb61ee3b841912d
test "$(git -C "$source" rev-parse HEAD:global.json)" = a64ebc07ca9d23c2d25c1c2130d2a7e173d32809
test "$(git -C "$source" rev-parse HEAD:NuGet.Config)" = 4d736c19ec5ff475609182bf1152633c566d1458
git -C "$source" diff --quiet --ignore-space-at-eol HEAD -- src Directory.Build.props Directory.Build.targets global.json NuGet.Config
progress fresh-cache
test ! -e "$work/packages"
test ! -e "$work/home"
test ! -e "$work/http-cache"
mkdir "$work/home" "$work/packages"
export HOME="$work/home" DOTNET_CLI_HOME="$work/home" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache" MSBUILDDISABLENODEREUSE=1
export NUGET_CERT_REVOCATION_MODE=offline NUGET_PLUGINS_CACHE_PATH="$work/plugins-cache"
unset NUGET_FALLBACK_PACKAGES NUGET_CREDENTIALPROVIDERS_PATH NUGET_PLUGIN_PATHS NiobiumReliabilitySourceRoot NiobiumWahaAdminPackageVersion NiobiumWahaHistory NiobiumWahaInvitation NiobiumAISourceRoot NiobiumAIPackageVersion
progress raw-manifest
while read -r sha path;do
 [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
 printf '%s  %s\n' "$sha" "${path##*/}"
done < "$fixture/packages.sha256" > "$work/flat.sha256"
test "$(wc -l < "$work/flat.sha256")" = 89
test "$(find "$work/feed" -maxdepth 1 -type f | wc -l)" = 89
progress exact-flat-hashes
(cd "$work/feed";sha256sum --check --strict --status "$work/flat.sha256")
# Verify the three actual consumed first-wave public packages' repository signatures.
for name in niobium.whatsapp.waha niobium.messaging.dapr niobium.messaging.servicebus;do
 progress "signature-$name"
 dotnet nuget verify "$work/feed/$name.5.0.122.nupkg" --all >/dev/null
done
printf '<configuration><packageSources><clear/><add key="fixture-flat" value="%s" /></packageSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>\n' "$work/feed" > "$work/NuGet.Config"
proj="$fixture/RetryFixture.csproj"
progress locked-restore
dotnet restore "$proj" --locked-mode --configfile "$work/NuGet.Config" --packages "$work/packages" --no-http-cache -p:NuGetAudit=false -p:RestoreAdditionalProjectSources= -p:RestoreFallbackFolders=
progress restored-cache-hashes
(cd "$work/packages";sha256sum --check --strict --status "$fixture/packages.sha256")
test "$(find "$work/packages" -name '*.nupkg' | wc -l)" = 89
test ! -e "$work/http-cache"
git -C "$source" diff --quiet --ignore-space-at-eol HEAD -- src Directory.Build.props Directory.Build.targets global.json NuGet.Config
progress offline-build
dotnet build "$proj" --no-restore -c Release -m:1 -nr:false -p:GeneratePackageOnBuild=false -p:FixtureOffline=true -o "$work/offline"
progress offline-selftest
dotnet "$work/offline/Intelliman.Server.Tests.dll" --self-test
progress real-build
dotnet build "$proj" --no-restore -c Release -m:1 -nr:false -p:GeneratePackageOnBuild=false -o "$work/real"
progress locked-bootstrap-complete
