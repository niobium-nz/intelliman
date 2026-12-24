#!/usr/bin/env bash
# Local-only proof: caller supplies new empty working directory, verified flat feed and exact source archive.
set -euo pipefail
umask 077
work="${1:?work directory}"
source="${2:?exact application source}"
fixture="${3:?fixture files}"
work=$(realpath "$work");source=$(realpath "$source");fixture=$(realpath "$fixture")
test "$(dotnet --version)" = 10.0.405
test ! -e "$work/packages" && test ! -e "$work/home" && test ! -e "$work/build"
mkdir "$work/home" "$work/build"
export HOME="$work/home" DOTNET_CLI_HOME="$work/home" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache" MSBUILDDISABLENODEREUSE=1
export NUGET_CERT_REVOCATION_MODE=offline NUGET_PLUGINS_CACHE_PATH="$work/plugins-cache"
unset NUGET_FALLBACK_PACKAGES NUGET_CREDENTIALPROVIDERS_PATH NUGET_PLUGIN_PATHS
(cd "$source"; sha256sum --check --strict --status "$fixture/sources.sha256")
# Prevent the existing projection contract glob from accepting extra files.
find "$source/src/Intelliman.Contracts" -type f -name '*.cs' | sed "s|^$source/||" | sort > "$work/actual-contracts"
awk '$2 ~ /^src\/Intelliman.Contracts\//{print $2}' "$fixture/sources.sha256" | sort > "$work/expected-contracts"
cmp "$work/actual-contracts" "$work/expected-contracts"
while read -r sha path; do
  [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]
  printf '%s  %s\n' "$sha" "${path##*/}"
done < "$fixture/packages.sha256" > "$work/flat.sha256"
test "$(wc -l < "$work/flat.sha256")" = 34
test "$(find "$work/feed" -type f | wc -l)" = 34
(cd "$work/feed";sha256sum --check --strict --status "$work/flat.sha256")
cp "$fixture/"{GateFixture.csproj,Program.cs,FixtureManifest.cs,RealRun.cs,ReplayFixture.cs} "$work/build/"
printf '<configuration><packageSources><clear/><add key="fixture-flat" value="%s" /></packageSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>\n' "$work/feed" > "$work/NuGet.Config"
dotnet restore "$work/build/GateFixture.csproj" --configfile "$work/NuGet.Config" --packages "$work/packages" --no-http-cache -p:RestoreAdditionalProjectSources= -p:RestoreFallbackFolders= -p:IntellimanSource="$source"
(cd "$work/packages";sha256sum --check --strict --status "$fixture/packages.sha256")
test "$(find "$work/packages" -name '*.nupkg' | wc -l)" = 34
test ! -e "$work/http-cache"
dotnet build "$work/build/GateFixture.csproj" --no-restore -c Release -p:IntellimanSource="$source" -p:FixtureOffline=true -o "$work/offline"
dotnet "$work/offline/GateFixture.dll" --self-test
dotnet build "$work/build/GateFixture.csproj" --no-restore -c Release -p:IntellimanSource="$source" -o "$work/real"
