#!/usr/bin/env bash
# Local-only restore/build/self-test; the real harness is compiled, never executed here.
set -euo pipefail
umask 077
work=$(realpath "${1:?fixture workspace}")
fixture=$(realpath "${2:?fixture source files}")
test "$(dotnet --version)" = 10.0.405
test ! -e "$work/packages" && test ! -e "$work/harness" && test ! -e "$work/http-cache"
mkdir -m700 "$work/packages" "$work/harness" "$work/local-home"
export HOME="$work/local-home" DOTNET_CLI_HOME="$work/local-home" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache" NUGET_PLUGINS_CACHE_PATH="$work/plugins-cache" NUGET_CERT_REVOCATION_MODE=offline MSBUILDDISABLENODEREUSE=1
unset NUGET_FALLBACK_PACKAGES NUGET_CREDENTIALPROVIDERS_PATH NUGET_PLUGIN_PATHS
for scope in app framework ai;do (cd "$work/$scope";sha256sum --check --strict --status "$fixture/$scope-sources.sha256");done
while read -r sha path;do [[ "$sha" =~ ^[0-9a-f]{64}$ && "$path" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]];printf '%s  %s\n' "$sha" "${path##*/}";done < "$fixture/packages.sha256" > "$work/flat.sha256"
test "$(wc -l < "$work/flat.sha256")" = 236
test "$(find "$work/feed" -mindepth 1 -maxdepth 1 -type f -name '*.nupkg' | wc -l)" = 236
test "$(find "$work/feed" -mindepth 1 -maxdepth 1 | wc -l)" = 236
(cd "$work/feed";sha256sum --check --strict --status "$work/flat.sha256")
cp "$fixture/"{PreprocessFixture.csproj,Manifest.cs,Program.cs,FixtureStorage.cs,RealRun.cs,OfflineRun.cs} "$work/harness/"
# Explicitly replace only NuGet source config in these disposable checkouts, never product source.
printf '<configuration><packageSources><clear/><add key="fixture-flat" value="%s"/></packageSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>\n' "$work/feed" > "$work/local.NuGet.Config"
for scope in app framework ai harness;do cp "$work/local.NuGet.Config" "$work/$scope/NuGet.Config";done
mkdir -p "$HOME/.nuget/NuGet";cp "$work/local.NuGet.Config" "$HOME/.nuget/NuGet/NuGet.Config"
cd "$work"
common=(-p:IntellimanSource="$work/app" -p:NiobiumReliabilitySourceRoot="$work/framework" -p:NiobiumAISourceRoot="$work/ai" -p:GeneratePackageOnBuild=false -p:RestoreLockedMode=false -p:NuGetAudit=false -p:RestoreAdditionalProjectSources= -p:RestoreFallbackFolders= -p:RestoreSources="$work/feed" -p:RestoreConfigFile="$work/local.NuGet.Config" -m:1 -nr:false)
projects=("$work/framework/Niobium.WhatsApp.Waha/Niobium.WhatsApp.Waha.csproj" "$work/framework/Niobium.Messaging.Dapr/Niobium.Messaging.Dapr.csproj" "$work/framework/Niobium.Messaging.ServiceBus/Niobium.Messaging.ServiceBus.csproj" "$work/harness/PreprocessFixture.csproj")
for project in "${projects[@]}";do dotnet restore "$project" --configfile "$work/local.NuGet.Config" --source "$work/feed" --packages "$work/packages" --no-http-cache --force "${common[@]}" --verbosity quiet;done
(cd "$work/packages";sha256sum --check --strict --status "$fixture/packages.sha256")
test "$(find "$work/packages" -type f -name '*.nupkg' | wc -l)" = 236
for i in 0 1 2;do dotnet build "${projects[$i]}" --no-restore -c Release "${common[@]}" --verbosity quiet;done
dotnet build "${projects[3]}" --no-restore -c Release -p:FixtureOffline=true "${common[@]}" --verbosity quiet
dotnet "$work/harness/bin/Release/net10.0/Intelliman.Server.Tests.dll" --self-test
dotnet build "${projects[3]}" --no-restore -c Release -p:FixtureOffline=false "${common[@]}" --verbosity quiet
# Fail closed if toolchain consulted a nonlocal cache despite source override.
test ! -d "$work/http-cache" || test -z "$(find "$work/http-cache" -type f -print -quit)"
