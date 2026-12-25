#!/usr/bin/env bash
set -euo pipefail
umask 077
work=$(realpath "${1:?fresh work root}"); app=$(realpath "${2:?app checkout}"); fixture="$app/scripts/direct/replay-native-fixture"
[[ "$app" == "$work/app" && ! -e "$work/packages" && ! -e "$work/build-home" ]]
test "$(dotnet --version)" = 10.0.405
mkdir -m700 "$work/build-home"
export HOME="$work/build-home" DOTNET_CLI_HOME="$work/build-home" DOTNET_NOLOGO=1 DOTNET_CLI_TELEMETRY_OPTOUT=1 NUGET_PACKAGES="$work/packages" NUGET_HTTP_CACHE_PATH="$work/http-cache" MSBUILDDISABLENODEREUSE=1
unset NUGET_FALLBACK_PACKAGES NUGET_CREDENTIALPROVIDERS_PATH NUGET_PLUGIN_PATHS NUGET_CERT_REVOCATION_MODE NiobiumReliabilitySourceRoot NiobiumAISourceRoot NiobiumAIPackageVersion NiobiumWahaHistory NiobiumWahaInvitation NiobiumWahaAdminPackageVersion BUILD_BUILDNUMBER
export IntellimanReplayAzureFixture=true
unset INTELLIMAN_REPLAY_FIXTURE_MODE INTELLIMAN_REPLAY_FIXTURE_NONCE INTELLIMAN_REPLAY_FIXTURE_ACCOUNT INTELLIMAN_REPLAY_FIXTURE_GATE INTELLIMAN_REPLAY_FIXTURE_TABLE INTELLIMAN_REPLAY_FIXTURE_IDENTITY
(cd "$app"; sha256sum --check --strict --status "$fixture/locks.sha256")
while read -r digest relative; do [[ "$digest" =~ ^[0-9a-f]{64}$ && "$relative" =~ ^\./[a-z0-9._-]+/[a-z0-9._-]+/[a-z0-9._-]+\.nupkg$ ]]; printf '%s  %s\n' "$digest" "${relative##*/}"; done < "$fixture/packages.sha256" > "$work/flat.sha256"
test "$(wc -l < "$work/flat.sha256")" = 138
test "$(find "$work/feed" -maxdepth 1 -type f | wc -l)" = 138
(cd "$work/feed";sha256sum --check --strict --status "$work/flat.sha256")
dotnet nuget verify "$work/feed/niobium.whatsapp.waha.5.0.122.nupkg" --all
cat > "$work/NuGet.Config" <<XML
<configuration><packageSources><clear/><add key="fixture-flat" value="$work/feed"/></packageSources><auditSources><clear/><add key="nuget.org" value="https://api.nuget.org/v3/index.json" protocolVersion="3"/></auditSources><fallbackPackageFolders><clear/></fallbackPackageFolders></configuration>
XML
mkdir -p "$HOME/.nuget/NuGet";cp "$work/NuGet.Config" "$HOME/.nuget/NuGet/NuGet.Config";cp "$work/NuGet.Config" "$app/NuGet.Config"
cd "$app"; project=tests/Intelliman.Server.Tests/Intelliman.Server.Tests.csproj
dotnet restore "$project" --configfile "$work/NuGet.Config" --packages "$work/packages" --locked-mode --no-http-cache -p:RestoreFallbackFolders= -p:RestoreAdditionalProjectSources= -p:NuGetAudit=true -p:NuGetAuditMode=all '-p:WarningsAsErrors=NU1900%3BNU1901%3BNU1902%3BNU1903%3BNU1904' -m:1 -nr:false
dotnet build "$project" -c Release --no-restore --disable-build-servers -m:1 -p:UseSharedCompilation=false
(cd "$work/packages";sha256sum --check --strict --status "$fixture/packages.sha256")
test "$(find "$work/packages" -name '*.nupkg' -type f | wc -l)" = 138
(cd "$app";sha256sum --check --strict --status "$fixture/locks.sha256")
dotnet "$app/tests/Intelliman.Server.Tests/bin/Release/net10.0/Intelliman.Server.Tests.dll" --minimum-expected-tests 3 --filter 'FullyQualifiedName~ReplayOperatorEndpointTests&FullyQualifiedName!~ActualAzureMappedReplayCustodyAndOneUsePermitAcrossFreshHosts'
echo 'PASS signed 5.0.122 exact locked graph and three offline replay checks.'
